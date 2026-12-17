"""
Global Windows hotkey registration (Win32 RegisterHotKey) and Shortcut Settings dialog.

Allows the user to customize the Capture Region shortcut (default: Alt+Shift+A,
avoiding Ctrl+Shift+S Save As conflicts) and trigger screen capture globally on
Windows even when SnapMark is minimized or behind other applications.
"""

from __future__ import annotations

import os
import sys
from typing import Callable

from PyQt6.QtCore import QAbstractNativeEventFilter, QKeyCombination, Qt, QTimer
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

DEFAULT_CAPTURE_SHORTCUT = "Alt+S"

PRESET_SHORTCUTS = [
    "Alt+S",
    "Alt+A",
    "Alt+Q",
    "Alt+X",
    "F9",
]

# Win32 constants
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000


def qt_key_to_win32_vk(key: Qt.Key) -> int | None:
    """Convert a Qt.Key enum value to a Windows Virtual-Key (VK) code."""
    k = int(key)
    # A-Z
    if int(Qt.Key.Key_A) <= k <= int(Qt.Key.Key_Z):
        return 0x41 + (k - int(Qt.Key.Key_A))
    # 0-9
    if int(Qt.Key.Key_0) <= k <= int(Qt.Key.Key_9):
        return 0x30 + (k - int(Qt.Key.Key_0))
    # F1-F24
    if int(Qt.Key.Key_F1) <= k <= int(Qt.Key.Key_F24):
        return 0x70 + (k - int(Qt.Key.Key_F1))

    special_map: dict[Qt.Key, int] = {
        Qt.Key.Key_Print: 0x2C,       # VK_SNAPSHOT
        Qt.Key.Key_SysReq: 0x2C,
        Qt.Key.Key_Pause: 0x13,       # VK_PAUSE
        Qt.Key.Key_Insert: 0x2D,      # VK_INSERT
        Qt.Key.Key_Delete: 0x2E,      # VK_DELETE
        Qt.Key.Key_Home: 0x24,        # VK_HOME
        Qt.Key.Key_End: 0x23,         # VK_END
        Qt.Key.Key_PageUp: 0x21,      # VK_PRIOR
        Qt.Key.Key_PageDown: 0x22,    # VK_NEXT
        Qt.Key.Key_Space: 0x20,       # VK_SPACE
        Qt.Key.Key_Tab: 0x09,         # VK_TAB
        Qt.Key.Key_Return: 0x0D,      # VK_RETURN
        Qt.Key.Key_Enter: 0x0D,
        Qt.Key.Key_Backspace: 0x08,   # VK_BACK
        Qt.Key.Key_ScrollLock: 0x91,  # VK_SCROLL
        Qt.Key.Key_QuoteLeft: 0xC0,   # VK_OEM_3 (`)
        Qt.Key.Key_Minus: 0xBD,       # VK_OEM_MINUS
        Qt.Key.Key_Equal: 0xBB,       # VK_OEM_PLUS
        Qt.Key.Key_BracketLeft: 0xDB,
        Qt.Key.Key_BracketRight: 0xDD,
        Qt.Key.Key_Backslash: 0xDC,
        Qt.Key.Key_Semicolon: 0xBA,
        Qt.Key.Key_Apostrophe: 0xDE,
        Qt.Key.Key_Comma: 0xBC,
        Qt.Key.Key_Period: 0xBE,
        Qt.Key.Key_Slash: 0xBF,
    }
    return special_map.get(key)


def parse_sequence_for_win32(seq_str: str) -> tuple[int, int] | None:
    """
    Parse a single-key QKeySequence string into (win32_modifiers, win32_vk).
    Returns None if empty, multi-chord, or unsupported key.
    """
    seq = QKeySequence(seq_str)
    if seq.isEmpty() or seq.count() != 1:
        return None

    comb: QKeyCombination = seq[0]
    qt_mods = comb.keyboardModifiers()
    qt_key = comb.key()

    vk = qt_key_to_win32_vk(qt_key)
    if vk is None:
        return None

    win_mods = 0
    if qt_mods & Qt.KeyboardModifier.AltModifier:
        win_mods |= MOD_ALT
    if qt_mods & Qt.KeyboardModifier.ControlModifier:
        win_mods |= MOD_CONTROL
    if qt_mods & Qt.KeyboardModifier.ShiftModifier:
        win_mods |= MOD_SHIFT
    if qt_mods & Qt.KeyboardModifier.MetaModifier:
        win_mods |= MOD_WIN

    return win_mods, vk


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """
    Registers a system-wide Windows hotkey using Win32 RegisterHotKey and
    dispatches WM_HOTKEY events cleanly into Qt's event loop.
    """

    HOTKEY_ID = 0x534D  # 'SM' for SnapMark

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self._callback = callback
        self._registered = False
        self._installed = False
        self._current_sequence = ""

    @property
    def is_supported(self) -> bool:
        return (
            sys.platform == "win32"
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        )

    @property
    def is_registered(self) -> bool:
        return self._registered

    @property
    def current_sequence(self) -> str:
        return self._current_sequence

    def register(self, seq_str: str) -> tuple[bool, str]:
        """
        Register `seq_str` as a global Windows hotkey.
        Returns (success, message).
        """
        self.unregister()
        self._current_sequence = seq_str

        if not seq_str:
            return False, "Shortcut is empty."

        if not self.is_supported:
            return False, "Global hotkey is only active on native Windows desktop."

        parsed = parse_sequence_for_win32(seq_str)
        if parsed is None:
            return False, f"Key '{seq_str}' is not supported as a global Windows hotkey."

        win_mods, vk = parsed

        import ctypes

        user32 = ctypes.windll.user32
        ok = bool(user32.RegisterHotKey(None, self.HOTKEY_ID, win_mods | MOD_NOREPEAT, vk))
        if not ok:
            return (
                False,
                f"'{seq_str}' is already used by Windows or another app. "
                "It will still work inside SnapMark, or pick another combo.",
            )

        app = QApplication.instance()
        if app is not None and not self._installed:
            app.installNativeEventFilter(self)
            self._installed = True

        self._registered = True
        return True, f"Global Windows hotkey '{seq_str}' is active."

    def unregister(self) -> None:
        if self._registered and sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.UnregisterHotKey(None, self.HOTKEY_ID)
        self._registered = False

    def cleanup(self) -> None:
        self.unregister()
        app = QApplication.instance()
        if app is not None and self._installed:
            app.removeNativeEventFilter(self)
            self._installed = False

    def nativeEventFilter(self, eventType: bytes, message: int) -> tuple[bool, int]:
        if self._registered and eventType == b"windows_generic_MSG":
            import ctypes
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                QTimer.singleShot(0, self._callback)
                return True, 0
        return False, 0


class HotkeySettingsDialog(QDialog):
    """Dialog allowing the user to customize the Capture Region shortcut & global hotkey."""

    def __init__(
        self,
        current_shortcut: str,
        global_enabled: bool,
        status_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Capture Shortcut Settings")
        self.setModal(True)
        self.setFixedWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Capture Region Shortcut")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(title)

        desc = QLabel(
            "Press your desired shortcut key combination below (avoid Ctrl+Shift+S if "
            "you use it for Save As in other programs):"
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(desc)

        self.key_edit = QKeySequenceEdit(QKeySequence(current_shortcut), self)
        self.key_edit.setMaximumSequenceLength(1)
        self.key_edit.setStyleSheet(
            "background-color: #1e293b; color: #f8fafc; border: 1px solid #38bdf8; "
            "border-radius: 6px; padding: 8px 10px; font-size: 14px; font-weight: 600;"
        )
        layout.addWidget(self.key_edit)

        # Quick presets row
        preset_lbl = QLabel("Quick Presets (no Save As conflict):")
        preset_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(preset_lbl)

        presets_row = QHBoxLayout()
        presets_row.setSpacing(6)
        for preset in PRESET_SHORTCUTS:
            btn = QPushButton(preset, self)
            btn.setStyleSheet("padding: 4px 8px; font-size: 11px;")
            btn.clicked.connect(
                lambda _checked=False, p=preset: self.key_edit.setKeySequence(QKeySequence(p))
            )
            presets_row.addWidget(btn)
        layout.addLayout(presets_row)

        self.chk_global = QCheckBox(
            "Enable Global Windows Hotkey (capture even when SnapMark is minimized/background)",
            self,
        )
        self.chk_global.setChecked(global_enabled)
        self.chk_global.setStyleSheet("color: #e2e8f0; padding-top: 4px;")
        layout.addWidget(self.chk_global)

        if status_text:
            lbl_status = QLabel(status_text)
            lbl_status.setWordWrap(True)
            lbl_status.setStyleSheet("color: #38bdf8; font-size: 11px;")
            layout.addWidget(lbl_status)

        layout.addSpacing(6)

        btn_row = QHBoxLayout()
        btn_reset = QPushButton("Reset Default", self)
        btn_reset.clicked.connect(self._reset_default)
        btn_row.addWidget(btn_reset)
        btn_row.addStretch(1)

        btn_cancel = QPushButton("Cancel", self)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_save = QPushButton("Save Shortcut", self)
        btn_save.setObjectName("PrimaryButton")
        btn_save.clicked.connect(self.accept)
        btn_row.addWidget(btn_save)

        layout.addLayout(btn_row)

    def _reset_default(self) -> None:
        self.key_edit.setKeySequence(QKeySequence(DEFAULT_CAPTURE_SHORTCUT))
        self.chk_global.setChecked(True)

    def selected_shortcut(self) -> str:
        text = self.key_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText).strip()
        return text or DEFAULT_CAPTURE_SHORTCUT

    def global_hotkey_enabled(self) -> bool:
        return self.chk_global.isChecked()
