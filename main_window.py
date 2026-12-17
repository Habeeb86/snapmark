"""
Main application window for the Screen Capture & Object-Based Image Annotator.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QSettings, Qt, QTimer
from PyQt6.QtGui import QAction, QCloseEvent, QColor, QImage, QKeyEvent, QKeySequence, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QStackedWidget,
    QStatusBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from canvas import AnnotationScene, AnnotationView, Tool
from capture import CropOverlay, grab_primary_screen_normalized, grab_virtual_desktop
from commands import PropertyChangeCommand
from hotkeys import DEFAULT_CAPTURE_SHORTCUT, GlobalHotkeyManager, HotkeySettingsDialog
from icons import (
    icon_arrow,
    icon_blur,
    icon_crop,
    icon_ellipse,
    icon_rect,
    icon_select,
    icon_text,
)
from updater import UpdateCheckWorker, UpdateDialog, UpdateInfo
from version import APP_VERSION

SWATCH_COLORS = [
    ("#ef4444", "Red"),
    ("#f97316", "Orange"),
    ("#eab308", "Yellow"),
    ("#22c55e", "Green"),
    ("#38bdf8", "Sky"),
    ("#3b82f6", "Blue"),
    ("#a855f7", "Purple"),
    ("#ffffff", "White"),
    ("#0f172a", "Black"),
]

TOOL_HINTS: dict[Tool, str] = {
    Tool.SELECT: "Click to select • Drag to move • Drag handles to resize • Double-click text to edit • Del/Backspace to delete",
    Tool.RECT: "Click and drag to draw rectangle • Hold Shift for a perfect square",
    Tool.ELLIPSE: "Click and drag to draw ellipse • Hold Shift for a perfect circle",
    Tool.ARROW: "Click and drag to draw directional arrow • Hold Shift to snap to 15° angles",
    Tool.TEXT: "Click anywhere to type inline text • Click existing text to edit • Esc to finish",
    Tool.BLUR: "Click and drag over sensitive areas to blur/pixelate • Move or resize anytime to recalculate dynamically",
}

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0b1120;
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QFrame#TopBar, QFrame#StyleBar {
    background-color: #111827;
    border-bottom: 1px solid #1e293b;
}
QFrame#ToolRail {
    background-color: #111827;
    border-right: 1px solid #1e293b;
}
QFrame#Divider {
    background-color: #1e293b;
}
QPushButton {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #293548;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #0f172a;
}
QPushButton:disabled {
    background-color: #111827;
    color: #475569;
    border-color: #1e293b;
}
QPushButton#PrimaryButton {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #38bdf8;
    font-weight: 600;
}
QPushButton#PrimaryButton:hover {
    background-color: #0369a1;
}
QPushButton#SuccessButton {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #34d399;
    font-weight: 600;
}
QPushButton#SuccessButton:hover {
    background-color: #047857;
}
QPushButton#DangerButton {
    background-color: #1e293b;
    color: #fca5a5;
    border: 1px solid #7f1d1d;
}
QPushButton#DangerButton:hover {
    background-color: #7f1d1d;
    color: #ffffff;
}
QToolButton.toolBtn {
    background-color: transparent;
    color: #cbd5e1;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 8px 6px;
    font-size: 11px;
    font-weight: 500;
}
QToolButton.toolBtn:hover {
    background-color: #1e293b;
    color: #f8fafc;
}
QToolButton.toolBtn:checked {
    background-color: #0c4a6e;
    color: #38bdf8;
    border: 1px solid #38bdf8;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #1e293b;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #38bdf8;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #f8fafc;
    border: 2px solid #0284c7;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QComboBox {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px 10px;
}
QComboBox QAbstractItemView {
    background-color: #1e293b;
    color: #e2e8f0;
    selection-background-color: #0284c7;
}
QStatusBar {
    background-color: #0f172a;
    color: #94a3b8;
    border-top: 1px solid #1e293b;
}
QFrame#WelcomeCard {
    background-color: #111827;
    border: 1px solid #1e293b;
    border-radius: 16px;
}
"""


class MainWindow(QMainWindow):
    """Primary desktop window orchestrating screen capture, annotation, and PNG export."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"SnapMark v{APP_VERSION} — Screen Capture & Object Annotator")
        self.resize(1260, 820)
        self.setMinimumSize(940, 620)
        self.setStyleSheet(DARK_STYLESHEET)

        self._app_dir = Path(__file__).resolve().parent
        self._overlay: CropOverlay | None = None
        self._last_save_dir = str(Path.home() / "Pictures")
        self._syncing_controls = False
        self._latest_update_info: UpdateInfo | None = None
        self._bg_update_worker: UpdateCheckWorker | None = None

        # Shortcut settings (persisted via QSettings) + Global Windows Hotkey
        self._settings = QSettings("SnapMark", "SnapMark")
        self._capture_shortcut: str = str(
            self._settings.value("capture_shortcut", DEFAULT_CAPTURE_SHORTCUT)
        )
        self._global_hotkey_enabled: bool = (
            str(self._settings.value("global_hotkey_enabled", "true")).lower() == "true"
        )
        self._global_hotkey_status: str = ""
        self._global_hotkey = GlobalHotkeyManager(self.start_region_capture)
        self._act_capture_region: QAction | None = None

        # Track live slider drag for single-step undo grouping
        self._slider_drag_state: dict[str, tuple[list[Any], list[Any]]] = {}

        self.scene = AnnotationScene(self)
        self.view = AnnotationView(self.scene, self)

        self._build_ui()
        self._build_shortcuts()
        self._connect_signals()
        self._apply_capture_shortcut(
            self._capture_shortcut, self._global_hotkey_enabled, persist=False, notify=False
        )
        self._refresh_action_states()

        # Silent background check for GitHub updates ~2.5s after launch (skip in headless tests)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            QTimer.singleShot(2500, self._check_updates_in_background)

    # =========================================================================
    # UI Construction
    # =========================================================================

    def _build_ui(self) -> None:
        root = QWidget(self)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_top_bar())
        root_layout.addWidget(self._build_style_bar())

        body = QWidget(self)
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        body_layout.addWidget(self._build_tool_rail())

        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._build_welcome_page())
        self.stack.addWidget(self.view)
        self.stack.setCurrentIndex(0)
        body_layout.addWidget(self.stack, 1)

        root_layout.addWidget(body, 1)
        self.setCentralWidget(root)

        self._build_status_bar()

    def _make_vdivider(self) -> QFrame:
        div = QFrame(self)
        div.setObjectName("Divider")
        div.setFixedWidth(1)
        div.setFixedHeight(24)
        return div

    def _build_top_bar(self) -> QFrame:
        bar = QFrame(self)
        bar.setObjectName("TopBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        # Capture group
        self.btn_capture_region = QPushButton("  Capture Region")
        self.btn_capture_region.setObjectName("PrimaryButton")
        self.btn_capture_region.setIcon(icon_crop())
        self.btn_capture_region.setToolTip(
            f"Capture a custom region of your screen ({self._capture_shortcut})"
        )
        self.btn_capture_region.clicked.connect(self.start_region_capture)
        layout.addWidget(self.btn_capture_region)

        self.btn_capture_full = QPushButton("Full Screen")
        self.btn_capture_full.setToolTip("Capture the entire primary screen immediately")
        self.btn_capture_full.clicked.connect(self.capture_full_screen)
        layout.addWidget(self.btn_capture_full)

        self.btn_open_image = QPushButton("Open Image…")
        self.btn_open_image.setToolTip("Open an existing image file to annotate (Ctrl+O)")
        self.btn_open_image.clicked.connect(self.open_image_file)
        layout.addWidget(self.btn_open_image)

        self.btn_shortcut = QPushButton(f"Hotkey: {self._capture_shortcut}")
        self.btn_shortcut.setToolTip(
            "Customize Capture Region shortcut & Global Windows Hotkey"
        )
        self.btn_shortcut.clicked.connect(self.open_shortcut_settings)
        layout.addWidget(self.btn_shortcut)

        layout.addWidget(self._make_vdivider())

        # History & object manipulation group
        self.btn_undo = QPushButton("Undo")
        self.btn_undo.setToolTip("Undo last action (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.scene.undo_stack.undo)
        layout.addWidget(self.btn_undo)

        self.btn_redo = QPushButton("Redo")
        self.btn_redo.setToolTip("Redo last undone action (Ctrl+Y)")
        self.btn_redo.clicked.connect(self.scene.undo_stack.redo)
        layout.addWidget(self.btn_redo)

        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Delete selected annotation(s) (Del / Backspace)")
        self.btn_delete.clicked.connect(self.scene.delete_selected)
        layout.addWidget(self.btn_delete)

        self.btn_clear_all = QPushButton("Clear All")
        self.btn_clear_all.setObjectName("DangerButton")
        self.btn_clear_all.setToolTip("Remove all annotations (undoable with Ctrl+Z)")
        self.btn_clear_all.clicked.connect(self.scene.clear_all_annotations)
        layout.addWidget(self.btn_clear_all)

        layout.addStretch(1)

        self.btn_update = QPushButton("Update")
        self.btn_update.setToolTip(
            f"Check GitHub for SnapMark updates (current: v{APP_VERSION})"
        )
        self.btn_update.clicked.connect(self.open_update_dialog)
        layout.addWidget(self.btn_update)

        layout.addWidget(self._make_vdivider())

        # Export group
        self.btn_copy_png = QPushButton("Copy to Clipboard")
        self.btn_copy_png.setToolTip("Deselect handles and copy clean PNG to clipboard (Ctrl+C)")
        self.btn_copy_png.clicked.connect(self.copy_to_clipboard)
        layout.addWidget(self.btn_copy_png)

        self.btn_save_png = QPushButton("Save PNG…")
        self.btn_save_png.setObjectName("SuccessButton")
        self.btn_save_png.setToolTip("Deselect handles and save timestamped PNG file (Ctrl+S)")
        self.btn_save_png.clicked.connect(self.save_png)
        layout.addWidget(self.btn_save_png)

        return bar

    def _build_style_bar(self) -> QFrame:
        bar = QFrame(self)
        bar.setObjectName("StyleBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(10)

        # Color swatches
        lbl_color = QLabel("Color:")
        lbl_color.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(lbl_color)

        self._swatch_buttons: list[tuple[QPushButton, QColor]] = []
        for hex_col, name in SWATCH_COLORS:
            btn = QPushButton()
            btn.setFixedSize(22, 22)
            btn.setToolTip(f"{name} ({hex_col})")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            col = QColor(hex_col)
            btn.clicked.connect(lambda _checked=False, c=col: self._on_color_chosen(c))
            self._swatch_buttons.append((btn, col))
            layout.addWidget(btn)

        self.btn_custom_color = QPushButton("Custom…")
        self.btn_custom_color.setFixedHeight(26)
        self.btn_custom_color.setToolTip("Pick any custom color")
        self.btn_custom_color.clicked.connect(self._open_color_dialog)
        layout.addWidget(self.btn_custom_color)
        self._update_color_swatch_styles(self.scene.color)

        layout.addWidget(self._make_vdivider())

        # Stroke width slider
        lbl_stroke = QLabel("Stroke:")
        lbl_stroke.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(lbl_stroke)

        self.slider_stroke = QSlider(Qt.Orientation.Horizontal)
        self.slider_stroke.setRange(1, 20)
        self.slider_stroke.setValue(self.scene.stroke_width)
        self.slider_stroke.setFixedWidth(95)
        self.slider_stroke.setToolTip("Stroke width for rectangles, ellipses, and arrows")
        layout.addWidget(self.slider_stroke)

        self.lbl_stroke_val = QLabel(f"{self.scene.stroke_width} px")
        self.lbl_stroke_val.setFixedWidth(36)
        layout.addWidget(self.lbl_stroke_val)

        layout.addWidget(self._make_vdivider())

        # Font size slider
        lbl_font = QLabel("Text:")
        lbl_font.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(lbl_font)

        self.slider_font = QSlider(Qt.Orientation.Horizontal)
        self.slider_font.setRange(10, 72)
        self.slider_font.setValue(self.scene.font_size)
        self.slider_font.setFixedWidth(95)
        self.slider_font.setToolTip("Font size for text annotations")
        layout.addWidget(self.slider_font)

        self.lbl_font_val = QLabel(f"{self.scene.font_size} pt")
        self.lbl_font_val.setFixedWidth(38)
        layout.addWidget(self.lbl_font_val)

        layout.addWidget(self._make_vdivider())

        # Blur mode & intensity slider
        lbl_blur = QLabel("Blur:")
        lbl_blur.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(lbl_blur)

        self.combo_blur_mode = QComboBox()
        self.combo_blur_mode.addItem("Pixelate", "pixelate")
        self.combo_blur_mode.addItem("Gaussian", "gaussian")
        self.combo_blur_mode.setToolTip("Switch between Mosaic/Pixelate and Gaussian Blur")
        self.combo_blur_mode.currentIndexChanged.connect(self._on_blur_mode_changed)
        layout.addWidget(self.combo_blur_mode)

        self.slider_blur = QSlider(Qt.Orientation.Horizontal)
        self.slider_blur.setRange(2, 40)
        self.slider_blur.setValue(self.scene.blur_intensity)
        self.slider_blur.setFixedWidth(95)
        self.slider_blur.setToolTip("Mosaic block size or Gaussian blur radius")
        layout.addWidget(self.slider_blur)

        self.lbl_blur_val = QLabel(f"{self.scene.blur_intensity}")
        self.lbl_blur_val.setFixedWidth(24)
        layout.addWidget(self.lbl_blur_val)

        layout.addStretch(1)

        # Wire slider live-preview + single-undo-step handlers
        self._wire_property_slider(
            self.slider_stroke, "stroke_width", self.lbl_stroke_val, "{} px", "Change Stroke Width"
        )
        self._wire_property_slider(
            self.slider_font, "font_size", self.lbl_font_val, "{} pt", "Change Font Size"
        )
        self._wire_property_slider(
            self.slider_blur, "blur_intensity", self.lbl_blur_val, "{}", "Change Blur Intensity"
        )

        return bar

    def _build_tool_rail(self) -> QFrame:
        rail = QFrame(self)
        rail.setObjectName("ToolRail")
        rail.setFixedWidth(78)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(8, 12, 8, 12)
        layout.setSpacing(6)

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_buttons: dict[Tool, QToolButton] = {}

        tools_spec = [
            (Tool.SELECT, "Select", "V", icon_select()),
            (Tool.RECT, "Rect", "R", icon_rect()),
            (Tool.ELLIPSE, "Ellipse", "E", icon_ellipse()),
            (Tool.ARROW, "Arrow", "A", icon_arrow()),
            (Tool.TEXT, "Text", "T", icon_text()),
            (Tool.BLUR, "Blur", "B", icon_blur()),
        ]

        for tool, label, shortcut, icon in tools_spec:
            btn = QToolButton(rail)
            btn.setProperty("class", "toolBtn")
            btn.setText(label)
            btn.setIcon(icon)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setCheckable(True)
            btn.setFixedWidth(62)
            btn.setToolTip(f"{label} ({shortcut})")
            btn.clicked.connect(lambda _checked=False, t=tool: self.scene.set_tool(t))
            self.tool_group.addButton(btn)
            self._tool_buttons[tool] = btn
            layout.addWidget(btn)

        self._tool_buttons[Tool.SELECT].setChecked(True)
        layout.addStretch(1)
        return rail

    def _build_welcome_page(self) -> QWidget:
        page = QWidget(self)
        outer = QVBoxLayout(page)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame(page)
        card.setObjectName("WelcomeCard")
        card.setFixedWidth(520)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(36, 36, 36, 36)
        cl.setSpacing(14)

        title = QLabel("SnapMark Studio")
        title.setStyleSheet("font-size: 24px; font-weight: 700; color: #f8fafc; background: transparent;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(title)

        subtitle = QLabel(
            "Native OS-level screen capture with non-destructive, object-based annotations, "
            "inline editable text, dynamic privacy blur/pixelation, and clean PNG export."
        )
        subtitle.setWordWrap(True)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #94a3b8; font-size: 13px; line-height: 1.5; background: transparent;")
        cl.addWidget(subtitle)

        cl.addSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        b_region = QPushButton("  Capture Region")
        b_region.setObjectName("PrimaryButton")
        b_region.setIcon(icon_crop())
        b_region.setMinimumHeight(40)
        b_region.clicked.connect(self.start_region_capture)
        btn_row.addWidget(b_region)

        b_full = QPushButton("Full Screen")
        b_full.setMinimumHeight(40)
        b_full.clicked.connect(self.capture_full_screen)
        btn_row.addWidget(b_full)

        b_open = QPushButton("Open Image…")
        b_open.setMinimumHeight(40)
        b_open.clicked.connect(self.open_image_file)
        btn_row.addWidget(b_open)

        cl.addLayout(btn_row)
        cl.addSpacing(8)

        self.lbl_welcome_tips = QLabel(
            f"Shortcuts:  V Select  •  R Rect  •  E Ellipse  •  A Arrow  •  T Text  •  B Blur\n"
            f"{self._capture_shortcut} Capture (customizable)  •  Ctrl+Z / Ctrl+Y Undo/Redo  •  Ctrl+C Copy  •  Ctrl+S Save"
        )
        self.lbl_welcome_tips.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_welcome_tips.setStyleSheet("color: #64748b; font-size: 11px; background: transparent;")
        cl.addWidget(self.lbl_welcome_tips)

        outer.addWidget(card)
        return page

    def _build_status_bar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)

        self.lbl_hint = QLabel(TOOL_HINTS[Tool.SELECT])
        self.lbl_hint.setStyleSheet("color: #94a3b8; padding-left: 6px;")
        sb.addWidget(self.lbl_hint, 1)

        self.lbl_dims = QLabel("No image")
        self.lbl_dims.setStyleSheet("color: #cbd5e1; padding: 0 10px;")
        sb.addPermanentWidget(self.lbl_dims)

        self.lbl_count = QLabel("0 objects")
        self.lbl_count.setStyleSheet("color: #cbd5e1; padding: 0 10px;")
        sb.addPermanentWidget(self.lbl_count)

        self.lbl_version = QLabel(f"v{APP_VERSION}")
        self.lbl_version.setStyleSheet("color: #64748b; padding: 0 8px;")
        sb.addPermanentWidget(self.lbl_version)

        # Zoom controls in status bar
        zoom_wrap = QWidget()
        zl = QHBoxLayout(zoom_wrap)
        zl.setContentsMargins(4, 2, 8, 2)
        zl.setSpacing(4)

        b_zout = QPushButton("-")
        b_zout.setFixedSize(24, 22)
        b_zout.setStyleSheet("padding: 0;")
        b_zout.setToolTip("Zoom Out (Ctrl + Scroll Down)")
        b_zout.clicked.connect(self.view.zoom_out)
        zl.addWidget(b_zout)

        self.btn_zoom_reset = QPushButton("100%")
        self.btn_zoom_reset.setFixedSize(50, 22)
        self.btn_zoom_reset.setStyleSheet("padding: 0; font-size: 11px;")
        self.btn_zoom_reset.setToolTip("Reset Zoom to 100%")
        self.btn_zoom_reset.clicked.connect(self.view.zoom_reset)
        zl.addWidget(self.btn_zoom_reset)

        b_zin = QPushButton("+")
        b_zin.setFixedSize(24, 22)
        b_zin.setStyleSheet("padding: 0;")
        b_zin.setToolTip("Zoom In (Ctrl + Scroll Up)")
        b_zin.clicked.connect(self.view.zoom_in)
        zl.addWidget(b_zin)

        b_zfit = QPushButton("Fit")
        b_zfit.setFixedSize(36, 22)
        b_zfit.setStyleSheet("padding: 0; font-size: 11px;")
        b_zfit.setToolTip("Fit Screenshot to Window")
        b_zfit.clicked.connect(self.view.zoom_fit)
        zl.addWidget(b_zfit)

        sb.addPermanentWidget(zoom_wrap)

    def _build_shortcuts(self) -> None:
        def add_act(seq: str | QKeySequence.StandardKey, slot: Any) -> QAction:
            act = QAction(self)
            act.setShortcut(QKeySequence(seq))
            act.triggered.connect(slot)
            self.addAction(act)
            return act

        self._act_capture_region = add_act(self._capture_shortcut, self.start_region_capture)
        add_act("Ctrl+O", self.open_image_file)
        add_act("Ctrl+S", self.save_png)
        add_act("Ctrl+Z", self._safe_undo)
        add_act("Ctrl+Y", self._safe_redo)
        add_act("Ctrl+Shift+Z", self._safe_redo)
        add_act("Ctrl+C", self._safe_copy)
        add_act("Ctrl+=", self.view.zoom_in)
        add_act("Ctrl+-", self.view.zoom_out)
        add_act("Ctrl+0", self.view.zoom_fit)

    def _connect_signals(self) -> None:
        self.scene.toolChanged.connect(self._on_tool_changed)
        self.scene.selectionChanged.connect(self._refresh_action_states)
        self.scene.selectionPropertiesChanged.connect(self._sync_controls_from_selection)
        self.scene.annotationCountChanged.connect(self._on_annotation_count_changed)
        self.scene.undo_stack.canUndoChanged.connect(self._refresh_action_states)
        self.scene.undo_stack.canRedoChanged.connect(self._refresh_action_states)
        self.view.zoomChanged.connect(self._on_zoom_changed)

    # =========================================================================
    # Screen Capture & File Loading
    # =========================================================================

    def start_region_capture(self) -> None:
        """Hide window briefly, capture virtual desktop, and open interactive crop overlay."""
        if self._overlay is not None:
            return
        self.scene.finish_active_text_editing()
        self.hide()
        QApplication.processEvents()
        # Allow OS compositor ~240ms to finish hiding the main window cleanly
        QTimer.singleShot(240, self._launch_crop_overlay)

    def open_shortcut_settings(self) -> None:
        """Open dialog to change the Capture Region shortcut and toggle Global Windows Hotkey."""
        dlg = HotkeySettingsDialog(
            current_shortcut=self._capture_shortcut,
            global_enabled=self._global_hotkey_enabled,
            status_text=self._global_hotkey_status,
            parent=self,
        )
        if dlg.exec() == HotkeySettingsDialog.DialogCode.Accepted:
            self.set_capture_shortcut(
                dlg.selected_shortcut(),
                global_enabled=dlg.global_hotkey_enabled(),
            )

    def set_capture_shortcut(
        self, shortcut: str, global_enabled: bool | None = None
    ) -> tuple[bool, str]:
        """Update and persist the Capture Region shortcut (in-app and global Windows hotkey)."""
        if global_enabled is None:
            global_enabled = self._global_hotkey_enabled
        return self._apply_capture_shortcut(
            shortcut, global_enabled, persist=True, notify=True
        )

    def _apply_capture_shortcut(
        self,
        shortcut: str,
        global_enabled: bool,
        persist: bool = True,
        notify: bool = True,
    ) -> tuple[bool, str]:
        cleaned = shortcut.strip() or DEFAULT_CAPTURE_SHORTCUT
        self._capture_shortcut = cleaned
        self._global_hotkey_enabled = bool(global_enabled)

        if self._act_capture_region is not None:
            self._act_capture_region.setShortcut(QKeySequence(cleaned))

        if self._global_hotkey_enabled:
            ok, msg = self._global_hotkey.register(cleaned)
        else:
            self._global_hotkey.unregister()
            ok, msg = True, f"In-app shortcut '{cleaned}' active (global hotkey disabled)."

        self._global_hotkey_status = msg
        self.btn_shortcut.setText(f"Hotkey: {cleaned}")
        self.btn_capture_region.setToolTip(
            f"Capture a custom region of your screen ({cleaned})"
        )
        self.lbl_welcome_tips.setText(
            f"Shortcuts:  V Select  •  R Rect  •  E Ellipse  •  A Arrow  •  T Text  •  B Blur\n"
            f"{cleaned} Capture (customizable)  •  Ctrl+Z / Ctrl+Y Undo/Redo  •  Ctrl+C Copy  •  Ctrl+S Save"
        )

        if persist:
            self._settings.setValue("capture_shortcut", cleaned)
            self._settings.setValue(
                "global_hotkey_enabled", "true" if self._global_hotkey_enabled else "false"
            )
            self._settings.sync()

        if notify:
            self._notify(msg, 5000)

        return ok, msg

    def open_update_dialog(self) -> None:
        """Open the GitHub software update dialog."""
        dlg = UpdateDialog(
            app_dir=self._app_dir,
            initial_info=self._latest_update_info,
            parent=self,
        )
        dlg.exec()

    def _check_updates_in_background(self) -> None:
        """Silently check GitHub for a newer release and highlight the Update button if found."""
        self._bg_update_worker = UpdateCheckWorker(APP_VERSION, self)
        self._bg_update_worker.finishedOk.connect(self._on_bg_update_checked)
        self._bg_update_worker.start()

    def _on_bg_update_checked(self, info: UpdateInfo) -> None:
        self._latest_update_info = info
        if info.has_update:
            self.btn_update.setText(f"Update v{info.latest_version}")
            self.btn_update.setObjectName("PrimaryButton")
            self.btn_update.setStyleSheet(
                "background-color: #d97706; color: #ffffff; border: 1px solid #fbbf24; font-weight: 600;"
            )
            self.btn_update.setToolTip(
                f"New version v{info.latest_version} available on GitHub! Click to update."
            )
            self._notify(f"New SnapMark update v{info.latest_version} is available — click Update!", 6000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._global_hotkey.cleanup()
        if self._bg_update_worker is not None and self._bg_update_worker.isRunning():
            self._bg_update_worker.quit()
            self._bg_update_worker.wait(500)
        super().closeEvent(event)

    def _launch_crop_overlay(self) -> None:
        desktop_pix, virtual_rect, dpr = grab_virtual_desktop()
        if desktop_pix.isNull():
            self.show()
            QMessageBox.warning(self, "Capture Failed", "Could not capture screen.")
            return

        self._overlay = CropOverlay(desktop_pix, virtual_rect, dpr)
        self._overlay.regionCaptured.connect(self._on_region_captured)
        self._overlay.captureCancelled.connect(self._on_capture_cancelled)
        self._overlay.show_overlay()

    def _on_region_captured(self, pixmap: QPixmap) -> None:
        self._overlay = None
        self.load_pixmap(pixmap)
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._notify(f"Captured {pixmap.width()} × {pixmap.height()} px region")

    def _on_capture_cancelled(self) -> None:
        self._overlay = None
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._notify("Screen capture cancelled")

    def capture_full_screen(self) -> None:
        """Hide window briefly and capture the entire primary display."""
        self.scene.finish_active_text_editing()
        self.hide()
        QApplication.processEvents()
        QTimer.singleShot(240, self._finish_full_screen_capture)

    def _finish_full_screen_capture(self) -> None:
        pix = grab_primary_screen_normalized()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if pix.isNull():
            QMessageBox.warning(self, "Capture Failed", "Could not capture primary screen.")
            return
        self.load_pixmap(pix)
        self._notify(f"Captured full screen ({pix.width()} × {pix.height()} px)")

    def open_image_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Image to Annotate",
            self._last_save_dir,
            "Images (*.png *.jpg *.jpeg *.bmp *.webp);;All Files (*)",
        )
        if not path:
            return
        pix = QPixmap(path)
        if pix.isNull():
            QMessageBox.warning(self, "Open Failed", f"Could not load image:\n{path}")
            return
        self._last_save_dir = str(Path(path).parent)
        self.load_pixmap(pix)
        self._notify(f"Opened {Path(path).name}")

    def load_pixmap(self, pixmap: QPixmap) -> None:
        """Load a QPixmap onto the annotation canvas and switch out of welcome view."""
        self.scene.set_base_pixmap(pixmap)
        self.stack.setCurrentWidget(self.view)
        self.lbl_dims.setText(f"{pixmap.width()} × {pixmap.height()} px")
        self._refresh_action_states()
        QTimer.singleShot(0, self.view.zoom_fit)

    # =========================================================================
    # Styling & Slider Sync (with smooth Undo grouping)
    # =========================================================================

    def _update_color_swatch_styles(self, active: QColor) -> None:
        active_hex = active.name().lower()
        for btn, col in self._swatch_buttons:
            is_active = col.name().lower() == active_hex
            border = "2px solid #38bdf8" if is_active else "1px solid #475569"
            btn.setStyleSheet(
                f"background-color: {col.name()}; border: {border}; border-radius: 11px; padding: 0;"
            )
        self.btn_custom_color.setStyleSheet(
            f"border-left: 6px solid {active.name()}; padding: 3px 10px;"
        )

    def _on_color_chosen(self, color: QColor) -> None:
        self._update_color_swatch_styles(color)
        self.scene.set_color(color, apply_to_selection=True)

    def _open_color_dialog(self) -> None:
        chosen = QColorDialog.getColor(self.scene.color, self, "Choose Annotation Color")
        if chosen.isValid():
            self._on_color_chosen(chosen)

    def _on_blur_mode_changed(self, _index: int) -> None:
        if self._syncing_controls:
            return
        mode = self.combo_blur_mode.currentData()
        if isinstance(mode, str):
            self.scene.set_blur_mode(mode, apply_to_selection=True)

    def _wire_property_slider(
        self,
        slider: QSlider,
        prop_name: str,
        label: QLabel,
        fmt: str,
        undo_desc: str,
    ) -> None:
        def on_pressed() -> None:
            targets = [
                it
                for it in self.scene.selectedItems()
                if hasattr(it, "get_annotation_property")
                and it.get_annotation_property(prop_name) is not None
            ]
            old_vals = [it.get_annotation_property(prop_name) for it in targets]
            self._slider_drag_state[prop_name] = (targets, old_vals)

        def on_changed(val: int) -> None:
            label.setText(fmt.format(val))
            if self._syncing_controls:
                return
            # Update scene defaults
            if prop_name == "stroke_width":
                self.scene.set_stroke_width(val, apply_to_selection=False)
            elif prop_name == "font_size":
                self.scene.set_font_size(val, apply_to_selection=False)
            elif prop_name == "blur_intensity":
                self.scene.set_blur_intensity(val, apply_to_selection=False)

            if prop_name in self._slider_drag_state:
                # Live preview while dragging without flooding undo stack
                targets, _ = self._slider_drag_state[prop_name]
                for it in targets:
                    it.set_annotation_property(prop_name, val)
            else:
                # Direct click / keyboard nudge on slider -> push single undo command
                self.scene._apply_property_to_selection(prop_name, val, undo_desc)

        def on_released() -> None:
            state = self._slider_drag_state.pop(prop_name, None)
            if not state:
                return
            targets, old_vals = state
            new_val = slider.value()
            if targets and any(old != new_val for old in old_vals):
                self.scene.undo_stack.push(
                    PropertyChangeCommand(
                        targets,
                        prop_name,
                        old_vals,
                        new_val,
                        description=undo_desc,
                    )
                )

        slider.sliderPressed.connect(on_pressed)
        slider.valueChanged.connect(on_changed)
        slider.sliderReleased.connect(on_released)

    def _sync_controls_from_selection(self, props: dict[str, Any]) -> None:
        self._syncing_controls = True
        try:
            if "color" in props and isinstance(props["color"], QColor):
                self._update_color_swatch_styles(props["color"])
                self.scene.set_color(props["color"], apply_to_selection=False)
            if "stroke_width" in props:
                val = int(props["stroke_width"])
                self.slider_stroke.setValue(val)
                self.lbl_stroke_val.setText(f"{val} px")
                self.scene.set_stroke_width(val, apply_to_selection=False)
            if "font_size" in props:
                val = int(props["font_size"])
                self.slider_font.setValue(val)
                self.lbl_font_val.setText(f"{val} pt")
                self.scene.set_font_size(val, apply_to_selection=False)
            if "blur_intensity" in props:
                val = int(props["blur_intensity"])
                self.slider_blur.setValue(val)
                self.lbl_blur_val.setText(f"{val}")
                self.scene.set_blur_intensity(val, apply_to_selection=False)
            if "blur_mode" in props:
                idx = self.combo_blur_mode.findData(props["blur_mode"])
                if idx >= 0:
                    self.combo_blur_mode.setCurrentIndex(idx)
                self.scene.set_blur_mode(props["blur_mode"], apply_to_selection=False)
        finally:
            self._syncing_controls = False

    # =========================================================================
    # Clean Export (Copy to Clipboard & Save Timestamped PNG)
    # =========================================================================

    def copy_to_clipboard(self) -> bool:
        """Deselect all objects and copy clean rendered PNG image to system clipboard."""
        image = self.scene.render_clean_image()
        if image.isNull():
            return False

        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False

        # Provide both native QImage and raw PNG MIME bytes for broadest app compatibility
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        buf.close()

        mime = QMimeData()
        mime.setImageData(image)
        mime.setData("image/png", ba)
        clipboard.setMimeData(mime)

        self._notify(f"Copied clean PNG ({image.width()} × {image.height()} px) to clipboard")
        return True

    def default_export_filename(self) -> str:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return f"screenshot_{stamp}.png"

    def save_png(self) -> bool:
        """Deselect all objects and save clean PNG with a timestamped default filename."""
        image = self.scene.render_clean_image()
        if image.isNull():
            return False

        default_dir = Path(self._last_save_dir)
        if not default_dir.exists():
            default_dir = Path.home()
        suggested = str(default_dir / self.default_export_filename())

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Annotated Screenshot as PNG",
            suggested,
            "PNG Image (*.png)",
        )
        if not file_path:
            return False
        if not file_path.lower().endswith(".png"):
            file_path += ".png"

        if not image.save(file_path, "PNG"):
            QMessageBox.critical(self, "Save Failed", f"Could not write PNG file:\n{file_path}")
            return False

        self._last_save_dir = str(Path(file_path).parent)
        self._notify(f"Saved {Path(file_path).name}")
        return True

    # =========================================================================
    # Safe Shortcut & State Handlers
    # =========================================================================

    def _safe_undo(self) -> None:
        editor = self.scene.active_text_editor()
        if editor is not None:
            editor.document().undo()
            return
        self.scene.undo_stack.undo()

    def _safe_redo(self) -> None:
        editor = self.scene.active_text_editor()
        if editor is not None:
            editor.document().redo()
            return
        self.scene.undo_stack.redo()

    def _safe_copy(self) -> None:
        editor = self.scene.active_text_editor()
        if editor is not None:
            selected_text = editor.textCursor().selectedText()
            if selected_text and QApplication.clipboard() is not None:
                QApplication.clipboard().setText(selected_text.replace("\u2029", "\n"))
            return
        if self.scene.has_image():
            self.copy_to_clipboard()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Single-key tool switching only when NOT editing inline text and no modifier keys held
        if (
            self.scene.active_text_editor() is None
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            key_map = {
                Qt.Key.Key_V: Tool.SELECT,
                Qt.Key.Key_R: Tool.RECT,
                Qt.Key.Key_E: Tool.ELLIPSE,
                Qt.Key.Key_A: Tool.ARROW,
                Qt.Key.Key_T: Tool.TEXT,
                Qt.Key.Key_B: Tool.BLUR,
            }
            tool = key_map.get(event.key())
            if tool is not None:
                self.scene.set_tool(tool)
                event.accept()
                return
        super().keyPressEvent(event)

    def _on_tool_changed(self, tool: Tool) -> None:
        btn = self._tool_buttons.get(tool)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        self.lbl_hint.setText(TOOL_HINTS.get(tool, ""))

    def _on_annotation_count_changed(self, count: int) -> None:
        word = "object" if count == 1 else "objects"
        self.lbl_count.setText(f"{count} {word}")
        self._refresh_action_states()

    def _on_zoom_changed(self, factor: float) -> None:
        self.btn_zoom_reset.setText(f"{int(round(factor * 100))}%")

    def _refresh_action_states(self, *_args: Any) -> None:
        has_img = self.scene.has_image()
        has_sel = len(self.scene.selectedItems()) > 0
        has_objs = len(self.scene.annotation_items()) > 0

        self.btn_undo.setEnabled(self.scene.undo_stack.canUndo())
        self.btn_redo.setEnabled(self.scene.undo_stack.canRedo())
        self.btn_delete.setEnabled(has_img and has_sel)
        self.btn_clear_all.setEnabled(has_img and has_objs)
        self.btn_copy_png.setEnabled(has_img)
        self.btn_save_png.setEnabled(has_img)

    def _notify(self, message: str, duration_ms: int = 3500) -> None:
        self.statusBar().showMessage(message, duration_ms)
