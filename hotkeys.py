"""
Global Windows hotkey registration (Win32 RegisterHotKey + Print Screen hook fallback),
Windows autostart helper, and Shortcut Settings dialog.

Supports replacing the Windows Print Screen (PrtSc / VK_SNAPSHOT) key directly,
as well as any custom 1-key or multi-key shortcut (Alt+S, Alt+A, F9, etc.).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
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

DEFAULT_CAPTURE_SHORTCUT = "Print"

PRESET_SHORTCUTS = [
    ("Print", "Print Screen"),
    ("Alt+S", "Alt+S"),
    ("Alt+A", "Alt+A"),
    ("Alt+Q", "Alt+Q"),
    ("F9", "F9"),
]

# Win32 constants
WM_HOTKEY = 0x0312
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WH_KEYBOARD_LL = 13
VK_SNAPSHOT = 0x2C
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
LLKHF_INJECTED = 0x10

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_NAME = "SnapMark"
KEYBOARD_REG_PATH = r"Control Panel\Keyboard"
WIN_SNIP_PRTSC_VALUE = "PrintScreenKeyForSnippingEnabled"


def set_windows_snipping_printscreen_enabled(enabled: bool) -> bool:
    """
    Toggle Windows 11's built-in 'Use the Print screen key to open screen capture'
    user setting (HKCU\\Control Panel\\Keyboard\\PrintScreenKeyForSnippingEnabled).
    Setting it to 0 prevents Windows Snipping Tool from stealing Print Screen.
    """
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEYBOARD_REG_PATH) as key:
            winreg.SetValueEx(key, WIN_SNIP_PRTSC_VALUE, 0, winreg.REG_DWORD, 1 if enabled else 0)
        return True
    except OSError:
        return False


def format_shortcut_label(seq_str: str) -> str:
    """Return a user-friendly display name for a QKeySequence string."""
    cleaned = seq_str.strip()
    if cleaned.lower() in ("print", "sysreq"):
        return "Print Screen"
    return cleaned or "Print Screen"


def is_autostart_enabled() -> bool:
    """Check whether SnapMark is configured to start automatically with Windows."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_REG_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_autostart_enabled(enabled: bool, app_dir: Path) -> bool:
    """Enable or disable launching SnapMark minimized in System Tray on Windows login."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                pythonw = app_dir / ".venv" / "Scripts" / "pythonw.exe"
                exe = str(pythonw) if pythonw.is_file() else sys.executable
                main_py = str(app_dir / "main.py")
                cmd = f'"{exe}" "{main_py}" --minimized'
                winreg.SetValueEx(key, RUN_REG_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, RUN_REG_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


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
        Qt.Key.Key_Print: VK_SNAPSHOT,
        Qt.Key.Key_SysReq: VK_SNAPSHOT,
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
    Registers a system-wide Windows hotkey using Win32 RegisterHotKey.

    When binding `Print` (Print Screen / VK_SNAPSHOT) on Windows 11 where
    Windows Snipping Tool may already reserve RegisterHotKey(VK_SNAPSHOT),
    cleanly falls back to a standard Win32 WH_KEYBOARD_LL hook targeting
    only VK_SNAPSHOT so Print Screen triggers SnapMark instead.
    """

    HOTKEY_ID = 0x534D  # 'SM' for SnapMark

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self._callback = callback
        self._registered = False
        self._installed = False
        self._current_sequence = ""
        self._ll_hook_handle: int = 0
        self._ll_proc: object | None = None
        self._last_prtsc_trigger: float = 0.0

    @property
    def is_supported(self) -> bool:
        return (
            sys.platform == "win32"
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        )

    @property
    def is_registered(self) -> bool:
        return self._registered or bool(self._ll_hook_handle)

    @property
    def current_sequence(self) -> str:
        return self._current_sequence

    def _install_printscreen_ll_hook(self) -> bool:
        """
        Install a low-level keyboard hook solely for bare Print Screen (VK_SNAPSHOT)
        when RegisterHotKey(VK_SNAPSHOT) is already held by Windows Snipping Tool.
        """
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            from ctypes import wintypes

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("vkCode", wintypes.DWORD),
                    ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t),
                ]

            LRESULT = ctypes.c_ssize_t
            HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

            user32 = ctypes.windll.user32
            user32.SetWindowsHookExW.argtypes = [
                ctypes.c_int,
                HOOKPROC,
                wintypes.HINSTANCE,
                wintypes.DWORD,
            ]
            user32.SetWindowsHookExW.restype = wintypes.HHOOK
            user32.CallNextHookEx.argtypes = [
                wintypes.HHOOK,
                ctypes.c_int,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.CallNextHookEx.restype = LRESULT
            user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL
            user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user32.GetAsyncKeyState.restype = ctypes.c_short

            def low_level_proc(nCode: int, wParam: int, lParam: int) -> int:
                if nCode >= 0 and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP):
                    kb = KBDLLHOOKSTRUCT.from_address(lParam)
                    if kb.vkCode == VK_SNAPSHOT and not (kb.flags & LLKHF_INJECTED):
                        # Only intercept bare Print Screen (no Ctrl/Alt/Shift held)
                        ctrl = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                        alt = bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000)
                        shift = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                        if not (ctrl or alt or shift):
                            # Trigger once with 350ms debounce (handles keyboards that send
                            # only KeyUp or both KeyDown+KeyUp) and swallow BOTH down & up
                            # so Windows 11 Snipping Tool (which triggers on KeyUp) never opens.
                            now = time.monotonic()
                            if now - self._last_prtsc_trigger >= 0.35:
                                self._last_prtsc_trigger = now
                                QTimer.singleShot(0, self._callback)
                            return 1
                return int(user32.CallNextHookEx(self._ll_hook_handle, nCode, wParam, lParam))

            proc = HOOKPROC(low_level_proc)
            hhook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, proc, None, 0)
            if hhook:
                self._ll_proc = proc
                self._ll_hook_handle = int(hhook)
                return True
        except Exception:
            pass
        return False

    def _uninstall_printscreen_ll_hook(self) -> None:
        if self._ll_hook_handle and sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
                user32.UnhookWindowsHookEx.restype = wintypes.BOOL
                user32.UnhookWindowsHookEx(self._ll_hook_handle)
            except Exception:
                pass
        self._ll_hook_handle = 0
        self._ll_proc = None

    def register(self, seq_str: str) -> tuple[bool, str]:
        """
        Register `seq_str` as a global Windows hotkey.
        Returns (success, message).
        """
        self.unregister()
        self._current_sequence = seq_str
        label = format_shortcut_label(seq_str)

        if not seq_str:
            return False, "Shortcut is empty."

        if not self.is_supported:
            return False, "Global hotkey is only active on native Windows desktop."

        parsed = parse_sequence_for_win32(seq_str)
        if parsed is None:
            return False, f"Key '{label}' is not supported as a global Windows hotkey."

        win_mods, vk = parsed

        # For bare Print Screen on Windows 10/11, ALWAYS prefer WH_KEYBOARD_LL
        # (swallowing both KeyDown and KeyUp) + disabling Windows Snipping Tool's
        # PrintScreen setting so Windows 11 Snipping Tool cannot intercept KeyUp first.
        if vk == VK_SNAPSHOT and win_mods == 0:
            set_windows_snipping_printscreen_enabled(False)
            if self._install_printscreen_ll_hook():
                return (
                    True,
                    "Print Screen (PrtSc) now opens SnapMark instead of Windows Snipping Tool.",
                )

        import ctypes

        user32 = ctypes.windll.user32
        ok = bool(user32.RegisterHotKey(None, self.HOTKEY_ID, win_mods | MOD_NOREPEAT, vk))
        if ok:
            app = QApplication.instance()
            if app is not None and not self._installed:
                app.installNativeEventFilter(self)
                self._installed = True
            self._registered = True
            return True, f"Global Windows hotkey '{label}' is active."

        return (
            False,
            f"'{label}' is already used by Windows or another app. "
            "It will still work inside SnapMark, or pick another combo.",
        )

    def unregister(self) -> None:
        if self._registered and sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.UnregisterHotKey(None, self.HOTKEY_ID)
        self._registered = False
        self._uninstall_printscreen_ll_hook()

    def cleanup(self) -> None:
        self.unregister()
        app = QApplication.instance()
        if app is not None and self._installed:
            app.removeNativeEventFilter(self)
            self._installed = False

    def nativeEventFilter(self, eventType: bytes, message: int) -> tuple[bool, int]:
        if self._registered and eventType == b"windows_generic_MSG":
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                QTimer.singleShot(0, self._callback)
                return True, 0
        return False, 0


class HotkeySettingsDialog(QDialog):
    """Dialog allowing the user to customize the Capture Region shortcut & Windows integration."""

    def __init__(
        self,
        current_shortcut: str,
        global_enabled: bool,
        autostart_enabled: bool = False,
        status_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Capture Shortcut Settings")
        self.setModal(True)
        self.setFixedWidth(470)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Capture Region Shortcut")
        title.setObjectName("DialogTitle")
        layout.addWidget(title)

        desc = QLabel(
            "Press your desired shortcut below, or click 'Print Screen' to replace "
            "Windows' built-in Print Screen key with SnapMark:"
        )
        desc.setWordWrap(True)
        desc.setObjectName("StatusText")
        layout.addWidget(desc)

        self.key_edit = QKeySequenceEdit(QKeySequence(current_shortcut), self)
        self.key_edit.setMaximumSequenceLength(1)
        layout.addWidget(self.key_edit)

        # Quick presets row
        preset_lbl = QLabel("Quick Presets:")
        preset_lbl.setObjectName("StatusText")
        layout.addWidget(preset_lbl)

        presets_row = QHBoxLayout()
        presets_row.setSpacing(6)
        for seq_code, label in PRESET_SHORTCUTS:
            btn = QPushButton(label, self)
            if seq_code == "Print":
                btn.setObjectName("PrimaryButton")
            btn.setStyleSheet("padding: 5px 8px; font-size: 11px;")
            btn.clicked.connect(
                lambda _checked=False, p=seq_code: self.key_edit.setKeySequence(QKeySequence(p))
            )
            presets_row.addWidget(btn)
        layout.addLayout(presets_row)

        self.chk_global = QCheckBox(
            "Enable Global Windows Hotkey (works anywhere, even when SnapMark is in System Tray)",
            self,
        )
        self.chk_global.setChecked(global_enabled)
        layout.addWidget(self.chk_global)

        self.chk_autostart = QCheckBox(
            "Start SnapMark automatically when Windows starts (quietly in System Tray)",
            self,
        )
        self.chk_autostart.setChecked(autostart_enabled)
        layout.addWidget(self.chk_autostart)

        if status_text:
            lbl_status = QLabel(status_text)
            lbl_status.setWordWrap(True)
            lbl_status.setStyleSheet("color: #0284c7; font-size: 11px;")
            layout.addWidget(lbl_status)

        layout.addSpacing(6)

        btn_row = QHBoxLayout()
        btn_reset = QPushButton("Reset (Print Screen)", self)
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

    def autostart_enabled(self) -> bool:
        return self.chk_autostart.isChecked()
