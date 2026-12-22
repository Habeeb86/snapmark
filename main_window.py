"""
Main application window for the Screen Capture & Object-Based Image Annotator.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QSettings, Qt, QTimer, QUrl
from PyQt6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QPixmap,
    QShowEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from canvas import AnnotationScene, AnnotationView, Tool
from capture import (
    CropOverlay,
    bring_window_to_front_win32,
    grab_primary_screen_normalized,
    grab_virtual_desktop,
)
from commands import PropertyChangeCommand
from hotkeys import (
    DEFAULT_CAPTURE_SHORTCUT,
    GlobalHotkeyManager,
    HotkeySettingsDialog,
    format_shortcut_label,
    is_autostart_enabled,
    set_autostart_enabled,
)
from icons import (
    icon_arrow,
    icon_blur,
    icon_crop,
    icon_ellipse,
    icon_emoji,
    icon_line,
    icon_rect,
    icon_select,
    icon_text,
)
from ocr import DEFAULT_OCR_LANGUAGE, OcrResultData, OcrWorker, has_rapidocr, list_ocr_languages
from themes import get_stylesheet, get_theme_colors
from translator import (
    DEFAULT_TARGET_LANGUAGE,
    TARGET_LANGUAGES,
    TranslateResult,
    TranslateWorker,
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
    Tool.LINE: "Click and drag to draw straight line • Hold Shift to snap to 15° angles",
    Tool.TEXT: "Click anywhere to type inline text • Click existing text to edit • Esc to finish",
    Tool.EMOJI: "Click anywhere to stamp emoji sticker • Click and drag to stamp at a custom size",
    Tool.BLUR: "Click and drag over sensitive areas to blur/pixelate • Move or resize anytime to recalculate dynamically",
}

EMOJI_CATEGORIES: list[tuple[str, list[str]]] = [
    ("Status & Highlights", ["✅", "❌", "⚠️", "❗", "❓", "💡", "🔥", "⭐"]),
    ("Pointers & Numbers", ["👉", "👈", "👆", "👇", "1️⃣", "2️⃣", "3️⃣", "4️⃣"]),
    ("Reactions & Faces", ["👍", "👎", "👀", "🎯", "😀", "😂", "😍", "🤔"]),
    ("Work & Tech", ["📌", "🚀", "💻", "🔒", "🔑", "⚡", "💬", "🎉"]),
]


class MainWindow(QMainWindow):
    """Primary desktop window orchestrating screen capture, annotation, and PNG export."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"SnapMark v{APP_VERSION} — Screen Capture & Object Annotator")
        self.resize(1260, 820)
        self.setMinimumSize(940, 620)

        self._app_dir = Path(__file__).resolve().parent
        self._win_icon_applied = False
        icon_path = self._app_dir / "snapmark.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self._overlay: CropOverlay | None = None
        self._capturing = False
        self._default_autosave_dir = str(Path.home() / "Pictures" / "SnapMark")
        self._last_save_dir = self._default_autosave_dir
        self._current_autosave_path: Path | None = None
        self._syncing_controls = False
        self._latest_update_info: UpdateInfo | None = None
        self._bg_update_worker: UpdateCheckWorker | None = None
        self._ocr_worker: OcrWorker | None = None
        self._translate_worker: TranslateWorker | None = None
        self._force_quit = False
        self._tray_notified_once = False
        self._tray: QSystemTrayIcon | None = None
        self._tray_act_capture: QAction | None = None

        # Shortcut & OCR settings (persisted via QSettings) + Global Windows Hotkey
        self._settings = QSettings("SnapMark", "SnapMark")
        self._capture_shortcut: str = str(
            self._settings.value("capture_shortcut", DEFAULT_CAPTURE_SHORTCUT)
        )
        self._global_hotkey_enabled: bool = (
            str(self._settings.value("global_hotkey_enabled", "true")).lower() == "true"
        )
        self._auto_ocr_enabled: bool = (
            str(self._settings.value("auto_ocr_enabled", "true")).lower() == "true"
        )
        saved_ocr_lang = str(self._settings.value("ocr_language", DEFAULT_OCR_LANGUAGE))
        # Upgrade legacy 'auto' setting from v1.1.x to built-in Thai+English OCR
        self._ocr_language: str = (
            DEFAULT_OCR_LANGUAGE if saved_ocr_lang == "auto" else saved_ocr_lang
        )
        self._translate_target: str = str(
            self._settings.value("translate_target", DEFAULT_TARGET_LANGUAGE)
        )
        self._auto_translate_enabled: bool = (
            str(self._settings.value("auto_translate_enabled", "false")).lower() == "true"
        )
        saved_theme = str(self._settings.value("theme", "dark")).lower()
        self._theme: str = "light" if saved_theme == "light" else "dark"
        self._auto_save_enabled: bool = (
            str(self._settings.value("auto_save_enabled", "true")).lower() == "true"
        )
        self._auto_save_dir: str = str(
            self._settings.value("auto_save_dir", self._default_autosave_dir)
        )
        self._last_save_dir = self._auto_save_dir
        self._global_hotkey_status: str = ""
        self._global_hotkey = GlobalHotkeyManager(self.start_region_capture)
        self._act_capture_region: QAction | None = None

        # Track live slider drag for single-step undo grouping
        self._slider_drag_state: dict[str, tuple[list[Any], list[Any]]] = {}

        self.scene = AnnotationScene(self)
        self.view = AnnotationView(self.scene, self)

        self._build_ui()
        self._build_shortcuts()
        self._setup_system_tray()
        self._connect_signals()
        self.set_theme(self._theme, persist=False)
        self._apply_capture_shortcut(
            self._capture_shortcut, self._global_hotkey_enabled, persist=False, notify=False
        )
        self._refresh_action_states()

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._cleanup_resources)

        # Silent background check for GitHub updates & OCR languages (skip in headless tests)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            QTimer.singleShot(800, self._populate_ocr_languages)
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

        self.ocr_panel = self._build_ocr_panel()
        self.ocr_panel.setVisible(False)
        body_layout.addWidget(self.ocr_panel)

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

        self.btn_shortcut = QPushButton(
            f"Hotkey: {format_shortcut_label(self._capture_shortcut)}"
        )
        self.btn_shortcut.setToolTip(
            "Customize Capture Region shortcut (e.g. Print Screen) & Global Windows Hotkey"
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

        self.btn_ocr = QPushButton("OCR / Translate")
        self.btn_ocr.setToolTip(
            "Extract text (OCR) and translate to another language (Ctrl+E)"
        )
        self.btn_ocr.clicked.connect(self.toggle_or_run_ocr)
        layout.addWidget(self.btn_ocr)

        self.btn_theme = QPushButton("☀ Light")
        self.btn_theme.setToolTip("Switch between Light and Dark theme")
        self.btn_theme.clicked.connect(self.toggle_theme)
        layout.addWidget(self.btn_theme)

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

        self.btn_history = QPushButton("History ▾")
        self.btn_history.setToolTip(
            "Auto-Save settings, open captures folder, and quick-load recent screenshots"
        )
        self.history_menu = QMenu(self.btn_history)
        self.history_menu.aboutToShow.connect(self._rebuild_history_menu)
        self.btn_history.setMenu(self.history_menu)
        layout.addWidget(self.btn_history)

        return bar

    def _build_style_bar(self) -> QFrame:
        bar = QFrame(self)
        bar.setObjectName("StyleBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(10)

        # Color swatches
        lbl_color = QLabel("Color:")
        lbl_color.setObjectName("MutedLabel")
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
        lbl_stroke.setObjectName("MutedLabel")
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
        lbl_font.setObjectName("MutedLabel")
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
        lbl_blur.setObjectName("MutedLabel")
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
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_buttons: dict[Tool, QToolButton] = {}

        def make_rail_btn(label: str, tooltip: str, icon: QIcon) -> QToolButton:
            btn = QToolButton(rail)
            btn.setProperty("class", "toolBtn")
            btn.setText(label)
            btn.setIcon(icon)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setCheckable(True)
            btn.setFixedWidth(62)
            btn.setToolTip(tooltip)
            self.tool_group.addButton(btn)
            layout.addWidget(btn)
            return btn

        tools_spec = [
            (Tool.SELECT, "Select", "Select / Move (V)", icon_select()),
            (Tool.RECT, "Rect", "Rectangle (R)", icon_rect()),
            (Tool.ELLIPSE, "Ellipse", "Ellipse / Circle (E)", icon_ellipse()),
            (Tool.ARROW, "Arrow", "Directional Arrow (A)", icon_arrow()),
            (Tool.LINE, "Line", "Straight Line (L)", icon_line()),
            (Tool.TEXT, "Text", "Editable Text (T)", icon_text()),
        ]
        for tool, label, tip, icon in tools_spec:
            btn = make_rail_btn(label, tip, icon)
            btn.clicked.connect(lambda _checked=False, t=tool: self.scene.set_tool(t))
            self._tool_buttons[tool] = btn

        # Emoji Sticker Picker menu
        self.btn_emoji = make_rail_btn(
            f"{self.scene.emoji} ▾",
            "Emoji Sticker Picker (M) — click to pick an emoji, then click or drag on canvas",
            icon_emoji(),
        )
        self.btn_emoji.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.emoji_menu = self._build_emoji_menu()
        self.btn_emoji.setMenu(self.emoji_menu)
        self._tool_buttons[Tool.EMOJI] = self.btn_emoji

        # Blur / Pixelate
        btn_blur = make_rail_btn("Blur", "Blur / Pixelate (B)", icon_blur())
        btn_blur.clicked.connect(lambda _checked=False: self.scene.set_tool(Tool.BLUR))
        self._tool_buttons[Tool.BLUR] = btn_blur

        self._tool_buttons[Tool.SELECT].setChecked(True)
        layout.addStretch(1)
        return rail

    def _build_emoji_menu(self) -> QMenu:
        menu = QMenu(self.btn_emoji)
        container = QWidget(menu)
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(10, 10, 10, 10)
        vbox.setSpacing(6)

        for cat_name, emojis in EMOJI_CATEGORIES:
            lbl = QLabel(cat_name, container)
            lbl.setObjectName("MutedLabel")
            vbox.addWidget(lbl)

            grid = QGridLayout()
            grid.setSpacing(4)
            for idx, em in enumerate(emojis):
                ebtn = QPushButton(em, container)
                ebtn.setObjectName("EmojiCell")
                ebtn.setFixedSize(36, 36)
                ebtn.setCursor(Qt.CursorShape.PointingHandCursor)
                ebtn.clicked.connect(lambda _checked=False, e=em: self._select_emoji(e))
                grid.addWidget(ebtn, idx // 8, idx % 8)
            vbox.addLayout(grid)

        # Custom emoji input (supports Win + . Windows emoji picker or pasting any Unicode emoji)
        custom_row = QHBoxLayout()
        custom_row.setSpacing(6)
        self.edit_custom_emoji = QLineEdit(container)
        self.edit_custom_emoji.setObjectName("CustomEmojiInput")
        self.edit_custom_emoji.setPlaceholderText("Any emoji (Win + .)")
        self.edit_custom_emoji.setMaxLength(8)
        self.edit_custom_emoji.returnPressed.connect(self._apply_custom_emoji)
        custom_row.addWidget(self.edit_custom_emoji, 1)

        btn_use_custom = QPushButton("Use", container)
        btn_use_custom.setObjectName("PrimaryButton")
        btn_use_custom.setStyleSheet("padding: 4px 10px; font-size: 12px;")
        btn_use_custom.clicked.connect(self._apply_custom_emoji)
        custom_row.addWidget(btn_use_custom)
        vbox.addLayout(custom_row)

        act = QWidgetAction(menu)
        act.setDefaultWidget(container)
        menu.addAction(act)
        return menu

    def _select_emoji(self, emoji_str: str) -> None:
        cleaned = emoji_str.strip()
        if not cleaned:
            return
        self.scene.set_emoji(cleaned, apply_to_selection=True)
        self.btn_emoji.setText(f"{cleaned} ▾")
        self.emoji_menu.close()
        self.scene.set_tool(Tool.EMOJI)

    def _apply_custom_emoji(self) -> None:
        text = self.edit_custom_emoji.text().strip()
        if text:
            self._select_emoji(text)
            self.edit_custom_emoji.clear()

    def _build_ocr_panel(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("OcrPanel")
        panel.setFixedWidth(350)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(7)

        # ---- OCR Header ----
        header = QHBoxLayout()
        title = QLabel("Extracted Text (OCR)")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)

        btn_hide = QPushButton("×")
        btn_hide.setFixedSize(26, 26)
        btn_hide.setStyleSheet("padding: 0; font-size: 16px; font-weight: 700;")
        btn_hide.setToolTip("Hide OCR & Translate panel")
        btn_hide.clicked.connect(lambda: self.ocr_panel.setVisible(False))
        header.addWidget(btn_hide)
        layout.addLayout(header)

        # Language & Re-scan row
        lang_row = QHBoxLayout()
        lang_row.setSpacing(6)
        self.combo_ocr_lang = QComboBox(panel)
        self.combo_ocr_lang.addItem("Thai + English (Built-in AI)", DEFAULT_OCR_LANGUAGE)
        self.combo_ocr_lang.setToolTip("Choose OCR recognition language")
        self.combo_ocr_lang.currentIndexChanged.connect(self._on_ocr_lang_changed)
        lang_row.addWidget(self.combo_ocr_lang, 1)

        self.btn_ocr_rescan = QPushButton("Scan", panel)
        self.btn_ocr_rescan.setObjectName("PrimaryButton")
        self.btn_ocr_rescan.setToolTip("Run OCR on the captured image now")
        self.btn_ocr_rescan.clicked.connect(self.run_ocr)
        lang_row.addWidget(self.btn_ocr_rescan)
        layout.addLayout(lang_row)

        self.chk_auto_ocr = QCheckBox("Auto-read text after every capture", panel)
        self.chk_auto_ocr.setChecked(self._auto_ocr_enabled)
        self.chk_auto_ocr.toggled.connect(self._on_auto_ocr_toggled)
        layout.addWidget(self.chk_auto_ocr)

        self.lbl_ocr_status = QLabel("Capture or open an image to extract text.")
        self.lbl_ocr_status.setObjectName("StatusText")
        self.lbl_ocr_status.setWordWrap(True)
        layout.addWidget(self.lbl_ocr_status)

        self.ocr_text_edit = QPlainTextEdit(panel)
        self.ocr_text_edit.setObjectName("OcrTextEdit")
        self.ocr_text_edit.setPlaceholderText("Extracted text from your screenshot will appear here...")
        layout.addWidget(self.ocr_text_edit, 1)

        self.lbl_ocr_tip = QLabel("")
        self.lbl_ocr_tip.setObjectName("SubtleHint")
        self.lbl_ocr_tip.setWordWrap(True)
        self.lbl_ocr_tip.setVisible(False)
        layout.addWidget(self.lbl_ocr_tip)

        # Copy & Save .txt actions for OCR
        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.btn_ocr_copy = QPushButton("Copy Text", panel)
        self.btn_ocr_copy.clicked.connect(self.copy_ocr_text)
        act_row.addWidget(self.btn_ocr_copy, 1)

        self.btn_ocr_save = QPushButton("Save .txt…", panel)
        self.btn_ocr_save.setObjectName("SuccessButton")
        self.btn_ocr_save.clicked.connect(self.save_ocr_text)
        act_row.addWidget(self.btn_ocr_save, 1)
        layout.addLayout(act_row)

        # ---- Horizontal Divider ----
        hdiv = QFrame(panel)
        hdiv.setObjectName("Divider")
        hdiv.setFixedHeight(1)
        layout.addWidget(hdiv)

        # ---- Translation Section ----
        tr_header = QHBoxLayout()
        tr_title = QLabel("Translate Text")
        tr_title.setObjectName("SubSectionTitle")
        tr_header.addWidget(tr_title)
        tr_header.addStretch(1)

        self.chk_auto_translate = QCheckBox("Auto", panel)
        self.chk_auto_translate.setChecked(self._auto_translate_enabled)
        self.chk_auto_translate.setToolTip("Automatically translate after OCR finishes")
        self.chk_auto_translate.toggled.connect(self._on_auto_translate_toggled)
        tr_header.addWidget(self.chk_auto_translate)
        layout.addLayout(tr_header)

        tr_row = QHBoxLayout()
        tr_row.setSpacing(6)
        self.combo_translate_lang = QComboBox(panel)
        for code, label in TARGET_LANGUAGES:
            self.combo_translate_lang.addItem(label, code)
        idx = self.combo_translate_lang.findData(self._translate_target)
        self.combo_translate_lang.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo_translate_lang.setToolTip("Choose target language for translation")
        self.combo_translate_lang.currentIndexChanged.connect(self._on_translate_lang_changed)
        tr_row.addWidget(self.combo_translate_lang, 1)

        self.btn_translate = QPushButton("Translate", panel)
        self.btn_translate.setObjectName("PrimaryButton")
        self.btn_translate.setToolTip("Translate extracted text to the selected language")
        self.btn_translate.clicked.connect(self.run_translation)
        tr_row.addWidget(self.btn_translate)
        layout.addLayout(tr_row)

        self.lbl_translate_status = QLabel("Select a target language and click Translate.")
        self.lbl_translate_status.setObjectName("StatusText")
        self.lbl_translate_status.setWordWrap(True)
        layout.addWidget(self.lbl_translate_status)

        self.translate_text_edit = QPlainTextEdit(panel)
        self.translate_text_edit.setObjectName("TranslateTextEdit")
        self.translate_text_edit.setPlaceholderText("Translated text will appear here...")
        layout.addWidget(self.translate_text_edit, 1)

        tr_act_row = QHBoxLayout()
        tr_act_row.setSpacing(8)
        self.btn_translate_copy = QPushButton("Copy Translation", panel)
        self.btn_translate_copy.clicked.connect(self.copy_translated_text)
        tr_act_row.addWidget(self.btn_translate_copy, 1)

        self.btn_translate_save = QPushButton("Save .txt…", panel)
        self.btn_translate_save.setObjectName("SuccessButton")
        self.btn_translate_save.clicked.connect(self.save_translated_text)
        tr_act_row.addWidget(self.btn_translate_save, 1)
        layout.addLayout(tr_act_row)

        return panel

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
        title.setObjectName("HeroTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(title)

        subtitle = QLabel(
            "Native OS-level screen capture with non-destructive, object-based annotations, "
            "inline editable text, dynamic privacy blur/pixelation, and clean PNG export."
        )
        subtitle.setObjectName("WelcomeSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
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
            f"Shortcuts:  V Select  •  R Rect  •  E Ellipse  •  A Arrow  •  L Line  •  T Text  •  M Emoji  •  B Blur\n"
            f"{self._capture_shortcut} Capture (customizable)  •  Ctrl+Z / Ctrl+Y Undo/Redo  •  Ctrl+C Copy  •  Ctrl+S Save"
        )
        self.lbl_welcome_tips.setObjectName("SubtleHint")
        self.lbl_welcome_tips.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self.lbl_welcome_tips)

        outer.addWidget(card)
        return page

    def _build_status_bar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)

        self.lbl_hint = QLabel(TOOL_HINTS[Tool.SELECT])
        self.lbl_hint.setObjectName("StatusText")
        sb.addWidget(self.lbl_hint, 1)

        self.lbl_dims = QLabel("No image")
        self.lbl_dims.setObjectName("BarMetric")
        sb.addPermanentWidget(self.lbl_dims)

        self.lbl_count = QLabel("0 objects")
        self.lbl_count.setObjectName("BarMetric")
        sb.addPermanentWidget(self.lbl_count)

        self.lbl_version = QLabel(f"v{APP_VERSION}")
        self.lbl_version.setObjectName("SubtleHint")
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
        add_act("Ctrl+E", self.toggle_or_run_ocr)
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
        # Guard against double-triggering (e.g. rapid F9 presses) or modal dialog deadlock
        if self._capturing or self._overlay is not None:
            return
        if QApplication.activeModalWidget() is not None:
            return

        self._capturing = True
        # Pause global hotkey while capturing so pressing F9 again cannot re-enter
        self._global_hotkey.unregister()

        self.scene.finish_active_text_editing()
        was_visible = self.isVisible() and not self.isMinimized()
        if was_visible:
            self.hide()
        # Allow OS compositor to finish hiding the main window cleanly (shorter if already hidden)
        delay_ms = 240 if was_visible else 40
        QTimer.singleShot(delay_ms, self._launch_crop_overlay)

    def open_shortcut_settings(self) -> None:
        """Open dialog to change the Capture Region shortcut and toggle Global Windows Hotkey."""
        # Pause global hotkey while recording a new shortcut so pressing the current key doesn't trigger capture
        self._global_hotkey.unregister()
        dlg = HotkeySettingsDialog(
            current_shortcut=self._capture_shortcut,
            global_enabled=self._global_hotkey_enabled,
            autostart_enabled=is_autostart_enabled(),
            status_text=self._global_hotkey_status,
            parent=self,
        )
        accepted = dlg.exec() == HotkeySettingsDialog.DialogCode.Accepted
        if accepted:
            set_autostart_enabled(dlg.autostart_enabled(), self._app_dir)
            self.set_capture_shortcut(
                dlg.selected_shortcut(),
                global_enabled=dlg.global_hotkey_enabled(),
            )
        else:
            # Re-enable previous global hotkey if user cancelled dialog
            self._apply_capture_shortcut(
                self._capture_shortcut,
                self._global_hotkey_enabled,
                persist=False,
                notify=False,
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

        if self._global_hotkey_enabled:
            ok, msg = self._global_hotkey.register(cleaned)
        else:
            self._global_hotkey.unregister()
            ok, msg = False, f"In-app shortcut '{cleaned}' active (global hotkey disabled)."

        # Avoid duplicate QAction + WM_HOTKEY firing at the same time:
        # Only bind the in-app QAction shortcut if Global Windows Hotkey is NOT registered.
        if self._act_capture_region is not None:
            if self._global_hotkey.is_registered:
                self._act_capture_region.setShortcut(QKeySequence())
            else:
                self._act_capture_region.setShortcut(QKeySequence(cleaned))

        self._global_hotkey_status = msg
        pretty = format_shortcut_label(cleaned)
        self.btn_shortcut.setText(f"Hotkey: {pretty}")
        self.btn_capture_region.setToolTip(
            f"Capture a custom region of your screen ({pretty})"
        )
        if self._tray is not None:
            self._tray.setToolTip(f"SnapMark v{APP_VERSION} — Press {pretty} to capture")
        if self._tray_act_capture is not None:
            self._tray_act_capture.setText(f"Capture Region ({pretty})")
        self.lbl_welcome_tips.setText(
            f"Shortcuts:  V Select  •  R Rect  •  E Ellipse  •  A Arrow  •  L Line  •  T Text  •  M Emoji  •  B Blur\n"
            f"{pretty} Capture (customizable)  •  Ctrl+Z / Ctrl+Y Undo/Redo  •  Ctrl+C Copy  •  Ctrl+S Save"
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

    def toggle_theme(self) -> None:
        """Toggle between Dark and Light UI themes."""
        next_theme = "light" if self._theme == "dark" else "dark"
        self.set_theme(next_theme, persist=True)
        self._notify(f"Switched to {'Light' if next_theme == 'light' else 'Dark'} theme")

    def set_theme(self, theme: str, persist: bool = True) -> None:
        """Apply 'dark' or 'light' theme live across window, dialogs, canvas, and tool icons."""
        norm = "light" if str(theme).lower() == "light" else "dark"
        self._theme = norm

        qss = get_stylesheet(norm)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)
        self.setStyleSheet(qss)

        colors = get_theme_colors(norm)
        self.view.set_theme(
            colors["canvas_bg"],
            colors["canvas_border"],
            int(colors["canvas_shadow_alpha"]),
        )
        self._refresh_tool_icons(colors["icon"])
        self._update_color_swatch_styles(self.scene.color)

        if hasattr(self, "btn_theme"):
            self.btn_theme.setText("🌙 Dark" if norm == "light" else "☀ Light")

        if persist:
            self._settings.setValue("theme", norm)
            self._settings.sync()

    def _refresh_tool_icons(self, icon_color: str) -> None:
        icon_map = {
            Tool.SELECT: icon_select(icon_color),
            Tool.RECT: icon_rect(icon_color),
            Tool.ELLIPSE: icon_ellipse(icon_color),
            Tool.ARROW: icon_arrow(icon_color),
            Tool.LINE: icon_line(icon_color),
            Tool.TEXT: icon_text(icon_color),
            Tool.EMOJI: icon_emoji(icon_color),
            Tool.BLUR: icon_blur(icon_color),
        }
        for tool, ic in icon_map.items():
            btn = self._tool_buttons.get(tool)
            if btn is not None:
                btn.setIcon(ic)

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

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._win_icon_applied:
            self._win_icon_applied = True
            self._apply_win32_taskbar_icon()

    def _apply_win32_taskbar_icon(self) -> None:
        """Explicitly bind snapmark.ico to the native Win32 window (Title bar + Taskbar)."""
        if (
            os.name != "nt"
            or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        ):
            return
        icon_path = self._app_dir / "snapmark.ico"
        if not icon_path.is_file():
            return
        try:
            import ctypes

            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1

            hicon_big = user32.LoadImageW(
                None, str(icon_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE
            )
            hicon_small = user32.LoadImageW(
                None, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE
            )
            if hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
            if hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
        except Exception:
            pass

    def closeEvent(self, event: QCloseEvent) -> None:
        # Close window to Windows System Tray so SnapMark & global hotkey keep running
        if not self._force_quit and self._tray is not None and self._tray.isVisible():
            event.ignore()
            self.hide()
            if not self._tray_notified_once:
                self._tray_notified_once = True
                self._tray.showMessage(
                    "SnapMark is running in the background",
                    f"Press {self._capture_shortcut} anytime to capture. "
                    "Right-click the SnapMark icon in the System Tray to Quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    3500,
                )
            return

        self._cleanup_resources()
        super().closeEvent(event)

    def _resume_global_hotkey_after_capture(self) -> None:
        self._capturing = False
        if self._global_hotkey_enabled:
            self._global_hotkey.register(self._capture_shortcut)
            if self._act_capture_region is not None and self._global_hotkey.is_registered:
                self._act_capture_region.setShortcut(QKeySequence())

    def _launch_crop_overlay(self) -> None:
        if self._overlay is not None:
            return
        desktop_pix, virtual_rect, dpr = grab_virtual_desktop()
        if desktop_pix.isNull():
            self._resume_global_hotkey_after_capture()
            self.restore_from_tray()
            QMessageBox.warning(self, "Capture Failed", "Could not capture screen.")
            return

        self._overlay = CropOverlay(desktop_pix, virtual_rect, dpr)
        self._overlay.regionCaptured.connect(self._on_region_captured)
        self._overlay.captureCancelled.connect(self._on_capture_cancelled)
        self._overlay.show_overlay()

    def _on_region_captured(self, pixmap: QPixmap) -> None:
        self._overlay = None
        self._resume_global_hotkey_after_capture()
        self.restore_from_tray()
        self.load_pixmap(pixmap)
        # Immediately copy captured screenshot to clipboard so user can press Ctrl+V right away
        self.copy_to_clipboard(silent=True)
        saved_path = self.auto_save_capture(pixmap)
        if saved_path is not None:
            self._notify(
                f"Captured {pixmap.width()} × {pixmap.height()} px — copied (Ctrl+V) & saved: {saved_path.name}"
            )
        else:
            self._notify(
                f"Captured {pixmap.width()} × {pixmap.height()} px — copied to clipboard (ready to Ctrl+V)"
            )

    def _on_capture_cancelled(self) -> None:
        self._overlay = None
        self._resume_global_hotkey_after_capture()
        self.restore_from_tray()
        self._notify("Screen capture cancelled")

    def capture_full_screen(self) -> None:
        """Hide window briefly and capture the entire primary display."""
        if self._capturing or self._overlay is not None:
            return
        self._capturing = True
        self._global_hotkey.unregister()
        self.scene.finish_active_text_editing()
        was_visible = self.isVisible() and not self.isMinimized()
        if was_visible:
            self.hide()
        delay_ms = 240 if was_visible else 40
        QTimer.singleShot(delay_ms, self._finish_full_screen_capture)

    def _finish_full_screen_capture(self) -> None:
        pix = grab_primary_screen_normalized()
        self._resume_global_hotkey_after_capture()
        self.restore_from_tray()
        if pix.isNull():
            QMessageBox.warning(self, "Capture Failed", "Could not capture primary screen.")
            return
        self.load_pixmap(pix)
        # Immediately copy captured full screen to clipboard for instant Ctrl+V
        self.copy_to_clipboard(silent=True)
        saved_path = self.auto_save_capture(pix)
        if saved_path is not None:
            self._notify(
                f"Captured full screen ({pix.width()} × {pix.height()} px) — copied (Ctrl+V) & saved: {saved_path.name}"
            )
        else:
            self._notify(
                f"Captured full screen ({pix.width()} × {pix.height()} px) — copied to clipboard (ready to Ctrl+V)"
            )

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
        if hasattr(self, "translate_text_edit"):
            self.translate_text_edit.clear()
            self.lbl_translate_status.setText("Select a target language and click Translate.")
        self._refresh_action_states()
        QTimer.singleShot(0, self.view.zoom_fit)

        # Auto-extract text from the newly captured/opened image when enabled
        if (
            self._auto_ocr_enabled
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        ):
            self.ocr_panel.setVisible(True)
            self.run_ocr()

    # =========================================================================
    # OCR (Extract Text from Captured Image)
    # =========================================================================

    def _populate_ocr_languages(self) -> None:
        langs = list_ocr_languages()
        self.combo_ocr_lang.blockSignals(True)
        self.combo_ocr_lang.clear()
        for entry in langs:
            tag = str(entry.get("tag", ""))
            name = str(entry.get("name", tag))
            if tag:
                self.combo_ocr_lang.addItem(name, tag)
        idx = self.combo_ocr_lang.findData(self._ocr_language)
        self.combo_ocr_lang.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo_ocr_lang.blockSignals(False)

        if not has_rapidocr():
            self.lbl_ocr_tip.setText(
                "Tip: Run install.bat or pip install rapidocr onnxruntime for built-in Thai+English OCR."
            )
            self.lbl_ocr_tip.setVisible(True)
        else:
            self.lbl_ocr_tip.setVisible(False)

    def _on_ocr_lang_changed(self, _index: int) -> None:
        lang = str(self.combo_ocr_lang.currentData() or DEFAULT_OCR_LANGUAGE)
        self._ocr_language = lang
        self._settings.setValue("ocr_language", lang)

    def _on_auto_ocr_toggled(self, checked: bool) -> None:
        self._auto_ocr_enabled = bool(checked)
        self._settings.setValue("auto_ocr_enabled", "true" if checked else "false")

    def toggle_or_run_ocr(self) -> None:
        """Show OCR panel and run text extraction if an image is loaded."""
        if not self.ocr_panel.isVisible():
            self.ocr_panel.setVisible(True)
            if self.scene.has_image():
                self.run_ocr()
        else:
            if self.scene.has_image() and not self.ocr_text_edit.toPlainText().strip():
                self.run_ocr()
            else:
                self.ocr_panel.setVisible(False)

    def run_ocr(self) -> None:
        """Start background OCR on the captured base screenshot."""
        if not self.scene.has_image():
            self.lbl_ocr_status.setText("No image loaded. Capture or open an image first.")
            return

        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            return

        self.ocr_panel.setVisible(True)
        self.btn_ocr_rescan.setEnabled(False)
        self.lbl_ocr_status.setText("Reading text (Thai + English)...")

        lang = str(
            self.combo_ocr_lang.currentData()
            or self._ocr_language
            or DEFAULT_OCR_LANGUAGE
        )
        self._ocr_worker = OcrWorker(self.scene.base_image, language_tag=lang, parent=self)
        self._ocr_worker.finishedOk.connect(self._on_ocr_finished)
        self._ocr_worker.failed.connect(self._on_ocr_failed)
        self._ocr_worker.start()

    def _on_ocr_finished(self, result: OcrResultData) -> None:
        self.btn_ocr_rescan.setEnabled(True)
        self.ocr_text_edit.setPlainText(result.text)
        line_count = len([ln for ln in result.lines if ln.strip()])
        if result.text.strip():
            self.lbl_ocr_status.setText(
                f"Detected {line_count} line(s) • Language: {result.language}"
            )
            if self._auto_translate_enabled:
                self.run_translation()
        else:
            self.lbl_ocr_status.setText(
                f"No text detected (Language: {result.language})."
            )

    def _on_ocr_failed(self, err: str) -> None:
        self.btn_ocr_rescan.setEnabled(True)
        self.lbl_ocr_status.setText(f"OCR error: {err}")

    def copy_ocr_text(self) -> bool:
        text = self.ocr_text_edit.toPlainText()
        if not text.strip():
            self._notify("No extracted text to copy")
            return False
        cb = QApplication.clipboard()
        if cb is None:
            return False
        cb.setText(text)
        self._notify("Copied extracted text to clipboard")
        return True

    def default_ocr_filename(self) -> str:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return f"ocr_text_{stamp}.txt"

    def save_ocr_text(self) -> bool:
        text = self.ocr_text_edit.toPlainText()
        if not text.strip():
            self._notify("No extracted text to save")
            return False

        default_dir = Path(self._last_save_dir)
        if not default_dir.exists():
            default_dir = Path.home()
        suggested = str(default_dir / self.default_ocr_filename())

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Extracted Text",
            suggested,
            "Text File (*.txt);;All Files (*)",
        )
        if not file_path:
            return False
        if not file_path.lower().endswith(".txt"):
            file_path += ".txt"

        try:
            Path(file_path).write_text(text, encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "Save Failed", f"Could not save text file:\n{exc}")
            return False

        self._last_save_dir = str(Path(file_path).parent)
        self._notify(f"Saved {Path(file_path).name}")
        return True

    # =========================================================================
    # Text Translation (Multilingual)
    # =========================================================================

    def _on_translate_lang_changed(self, _index: int) -> None:
        code = str(self.combo_translate_lang.currentData() or DEFAULT_TARGET_LANGUAGE)
        self._translate_target = code
        self._settings.setValue("translate_target", code)

    def _on_auto_translate_toggled(self, checked: bool) -> None:
        self._auto_translate_enabled = bool(checked)
        self._settings.setValue("auto_translate_enabled", "true" if checked else "false")

    def run_translation(self) -> None:
        """Translate the current text in the OCR box into the selected target language."""
        src_text = self.ocr_text_edit.toPlainText().strip()
        if not src_text:
            self.lbl_translate_status.setText("No text to translate. Scan or type text above first.")
            return

        if self._translate_worker is not None and self._translate_worker.isRunning():
            return

        target_code = str(
            self.combo_translate_lang.currentData()
            or self._translate_target
            or DEFAULT_TARGET_LANGUAGE
        )
        target_label = self.combo_translate_lang.currentText() or target_code

        self.btn_translate.setEnabled(False)
        self.lbl_translate_status.setText(f"Translating to {target_label}...")

        self._translate_worker = TranslateWorker(
            src_text, target_lang=target_code, source_lang="auto", parent=self
        )
        self._translate_worker.finishedOk.connect(self._on_translation_finished)
        self._translate_worker.failed.connect(self._on_translation_failed)
        self._translate_worker.start()

    def _on_translation_finished(self, result: TranslateResult) -> None:
        self.btn_translate.setEnabled(True)
        self.translate_text_edit.setPlainText(result.translated_text)
        self.lbl_translate_status.setText(
            f"Translated ({result.source_lang} → {result.target_lang})"
        )

    def _on_translation_failed(self, err: str) -> None:
        self.btn_translate.setEnabled(True)
        self.lbl_translate_status.setText(f"Translate error: {err}")

    def copy_translated_text(self) -> bool:
        text = self.translate_text_edit.toPlainText()
        if not text.strip():
            self._notify("No translated text to copy")
            return False
        cb = QApplication.clipboard()
        if cb is None:
            return False
        cb.setText(text)
        self._notify("Copied translated text to clipboard")
        return True

    def default_translation_filename(self) -> str:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        code = str(self.combo_translate_lang.currentData() or self._translate_target or "txt")
        return f"translated_{code}_{stamp}.txt"

    def save_translated_text(self) -> bool:
        text = self.translate_text_edit.toPlainText()
        if not text.strip():
            self._notify("No translated text to save")
            return False

        default_dir = Path(self._last_save_dir)
        if not default_dir.exists():
            default_dir = Path.home()
        suggested = str(default_dir / self.default_translation_filename())

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Translated Text",
            suggested,
            "Text File (*.txt);;All Files (*)",
        )
        if not file_path:
            return False
        if not file_path.lower().endswith(".txt"):
            file_path += ".txt"

        try:
            Path(file_path).write_text(text, encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "Save Failed", f"Could not save text file:\n{exc}")
            return False

        self._last_save_dir = str(Path(file_path).parent)
        self._notify(f"Saved {Path(file_path).name}")
        return True

    # =========================================================================
    # System Tray Icon & Background Mode (Close Window -> Stay Alive in Tray)
    # =========================================================================

    def _setup_system_tray(self) -> None:
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        icon_path = self._app_dir / "snapmark.ico"
        tray_icon = QIcon(str(icon_path)) if icon_path.exists() else icon_crop("#38bdf8")

        self._tray = QSystemTrayIcon(tray_icon, self)
        self._tray.setToolTip(
            f"SnapMark v{APP_VERSION} — Press {self._capture_shortcut} to capture"
        )

        menu = QMenu(self)
        self._tray_act_capture = menu.addAction(
            f"Capture Region ({self._capture_shortcut})", self.start_region_capture
        )
        menu.addAction("Capture Full Screen", self.capture_full_screen)
        menu.addSeparator()
        menu.addAction("Open SnapMark Window", self.restore_from_tray)
        menu.addAction("Open Captures Folder", self.open_autosave_folder)
        menu.addAction("Check for Updates…", self._open_update_from_tray)
        menu.addSeparator()
        menu.addAction("Quit SnapMark", self.quit_application)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restore_from_tray()

    def restore_from_tray(self) -> None:
        """Bring SnapMark back from the Windows System Tray to the foreground."""
        self.showNormal()
        self.raise_()
        self.activateWindow()
        bring_window_to_front_win32(self, topmost=False)

    def _open_update_from_tray(self) -> None:
        self.restore_from_tray()
        self.open_update_dialog()

    def quit_application(self) -> None:
        """Fully terminate SnapMark (called from System Tray -> Quit)."""
        self._force_quit = True
        self._cleanup_resources()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _cleanup_resources(self) -> None:
        self._global_hotkey.cleanup()
        if self._tray is not None:
            self._tray.hide()
        if self._bg_update_worker is not None and self._bg_update_worker.isRunning():
            self._bg_update_worker.quit()
            self._bg_update_worker.wait(500)
        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            self._ocr_worker.quit()
            self._ocr_worker.wait(500)
        if self._translate_worker is not None and self._translate_worker.isRunning():
            self._translate_worker.quit()
            self._translate_worker.wait(500)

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

    def copy_to_clipboard(self, silent: bool = False) -> bool:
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

        if not silent:
            # If user manually copies an annotated screenshot while Auto-Save is ON,
            # also save an `_annotated.png` copy alongside the original capture.
            annotated_saved = None
            if (
                self._auto_save_enabled
                and self._current_autosave_path is not None
                and len(self.scene.annotation_items()) > 0
            ):
                annotated_saved = self._save_annotated_companion(image)
            if annotated_saved is not None:
                self._notify(
                    f"Copied PNG ({image.width()} × {image.height()} px) & saved {annotated_saved.name}"
                )
            else:
                self._notify(
                    f"Copied clean PNG ({image.width()} × {image.height()} px) to clipboard"
                )
        return True

    # =========================================================================
    # Auto-Save & Capture History Folder
    # =========================================================================

    @property
    def auto_save_dir(self) -> Path:
        return Path(self._auto_save_dir)

    def set_auto_save_enabled(self, enabled: bool, persist: bool = True) -> None:
        self._auto_save_enabled = bool(enabled)
        if persist:
            self._settings.setValue("auto_save_enabled", "true" if self._auto_save_enabled else "false")
            self._settings.sync()

    def set_auto_save_dir(self, folder: str, persist: bool = True) -> None:
        cleaned = folder.strip()
        if not cleaned:
            return
        self._auto_save_dir = cleaned
        self._last_save_dir = cleaned
        if persist:
            self._settings.setValue("auto_save_dir", cleaned)
            self._settings.sync()

    def _unique_capture_path(self, folder: Path) -> Path:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        candidate = folder / f"screenshot_{stamp}.png"
        idx = 1
        while candidate.exists():
            candidate = folder / f"screenshot_{stamp}_{idx}.png"
            idx += 1
        return candidate

    def auto_save_capture(self, pixmap: QPixmap) -> Path | None:
        """Save a newly captured screenshot automatically to the Auto-Save folder."""
        self._current_autosave_path = None
        if not self._auto_save_enabled or pixmap.isNull():
            return None
        try:
            folder = self.auto_save_dir
            folder.mkdir(parents=True, exist_ok=True)
            target = self._unique_capture_path(folder)
            if pixmap.save(str(target), "PNG"):
                self._current_autosave_path = target
                return target
        except OSError:
            pass
        return None

    def _save_annotated_companion(self, image: QImage) -> Path | None:
        if self._current_autosave_path is None:
            return None
        try:
            stem = self._current_autosave_path.stem
            if not stem.endswith("_annotated"):
                target = self._current_autosave_path.with_name(f"{stem}_annotated.png")
            else:
                target = self._current_autosave_path
            target.parent.mkdir(parents=True, exist_ok=True)
            if image.save(str(target), "PNG"):
                return target
        except OSError:
            pass
        return None

    def list_recent_captures(self, limit: int = 8) -> list[Path]:
        """Return newest-first PNG files in the Auto-Save folder."""
        folder = self.auto_save_dir
        if not folder.is_dir():
            return []
        try:
            pngs = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".png"]
            pngs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return pngs[:limit]
        except OSError:
            return []

    def open_autosave_folder(self) -> None:
        """Create (if needed) and open the Auto-Save folder in the OS file manager."""
        folder = self.auto_save_dir
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def choose_autosave_folder(self) -> None:
        """Prompt user to pick a custom folder for Auto-Save captures."""
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Choose Auto-Save Captures Folder",
            str(self.auto_save_dir),
        )
        if chosen:
            self.set_auto_save_dir(chosen, persist=True)
            self._notify(f"Auto-Save folder set to: {chosen}")

    def _open_recent_capture(self, path: Path) -> None:
        pix = QPixmap(str(path))
        if pix.isNull():
            QMessageBox.warning(self, "Open Failed", f"Could not load image:\n{path}")
            return
        self._current_autosave_path = path
        self.load_pixmap(pix)
        self._notify(f"Loaded {path.name}")

    def _rebuild_history_menu(self) -> None:
        self.history_menu.clear()

        act_open = self.history_menu.addAction(f"Open Folder ({self.auto_save_dir.name})")
        act_open.setToolTip(str(self.auto_save_dir))
        act_open.triggered.connect(self.open_autosave_folder)

        act_toggle = QAction("Auto-Save Every Capture", self.history_menu)
        act_toggle.setCheckable(True)
        act_toggle.setChecked(self._auto_save_enabled)
        act_toggle.triggered.connect(lambda checked: self.set_auto_save_enabled(checked, persist=True))
        self.history_menu.addAction(act_toggle)

        act_change = self.history_menu.addAction("Change Auto-Save Folder…")
        act_change.triggered.connect(self.choose_autosave_folder)

        self.history_menu.addSeparator()

        recent = self.list_recent_captures(limit=8)
        if not recent:
            empty_act = self.history_menu.addAction("No recent captures yet")
            empty_act.setEnabled(False)
            return

        hdr = self.history_menu.addAction("Recent Captures:")
        hdr.setEnabled(False)
        for path in recent:
            act = self.history_menu.addAction(path.name)
            act.triggered.connect(lambda _checked=False, p=path: self._open_recent_capture(p))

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

    def _focused_side_text_edit(self) -> QPlainTextEdit | QLineEdit | None:
        if hasattr(self, "ocr_text_edit") and self.ocr_text_edit.hasFocus():
            return self.ocr_text_edit
        if hasattr(self, "translate_text_edit") and self.translate_text_edit.hasFocus():
            return self.translate_text_edit
        if hasattr(self, "edit_custom_emoji") and self.edit_custom_emoji.hasFocus():
            return self.edit_custom_emoji
        return None

    def _safe_undo(self) -> None:
        side = self._focused_side_text_edit()
        if side is not None:
            side.undo()
            return
        editor = self.scene.active_text_editor()
        if editor is not None:
            editor.document().undo()
            return
        self.scene.undo_stack.undo()

    def _safe_redo(self) -> None:
        side = self._focused_side_text_edit()
        if side is not None:
            side.redo()
            return
        editor = self.scene.active_text_editor()
        if editor is not None:
            editor.document().redo()
            return
        self.scene.undo_stack.redo()

    def _safe_copy(self) -> None:
        side = self._focused_side_text_edit()
        if side is not None:
            side.copy()
            return
        editor = self.scene.active_text_editor()
        if editor is not None:
            selected_text = editor.textCursor().selectedText()
            if selected_text and QApplication.clipboard() is not None:
                QApplication.clipboard().setText(selected_text.replace("\u2029", "\n"))
            return
        if self.scene.has_image():
            self.copy_to_clipboard()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Single-key tool switching only when NOT typing in inline text or OCR/Translate text boxes
        if (
            self._focused_side_text_edit() is None
            and self.scene.active_text_editor() is None
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            key_map = {
                Qt.Key.Key_V: Tool.SELECT,
                Qt.Key.Key_R: Tool.RECT,
                Qt.Key.Key_E: Tool.ELLIPSE,
                Qt.Key.Key_A: Tool.ARROW,
                Qt.Key.Key_L: Tool.LINE,
                Qt.Key.Key_T: Tool.TEXT,
                Qt.Key.Key_M: Tool.EMOJI,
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
        if hasattr(self, "btn_ocr"):
            self.btn_ocr.setEnabled(has_img)
        if hasattr(self, "btn_ocr_rescan"):
            self.btn_ocr_rescan.setEnabled(has_img)

    def _notify(self, message: str, duration_ms: int = 3500) -> None:
        self.statusBar().showMessage(message, duration_ms)
