"""
Automated headless verification suite for SnapMark (PyQt6).
Run with: QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication

from canvas import AnnotationScene, Tool
from capture import CropOverlay
from commands import AddItemCommand
from hotkeys import (
    DEFAULT_CAPTURE_SHORTCUT,
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    VK_SNAPSHOT,
    format_shortcut_label,
    parse_sequence_for_win32,
)
from items import (
    ArrowAnnotationItem,
    BlurAnnotationItem,
    EllipseAnnotationItem,
    EmojiAnnotationItem,
    LineAnnotationItem,
    RectAnnotationItem,
    TextAnnotationItem,
)
from main_window import MainWindow
from ocr import DEFAULT_OCR_LANGUAGE, OcrResultData, group_boxes_into_lines, has_rapidocr
from single_instance import SingleInstanceGuard
from translator import DEFAULT_TARGET_LANGUAGE, TARGET_LANGUAGES, TranslateResult, split_text_chunks
from updater import (
    apply_update_from_zip,
    extract_version_from_source,
    is_newer_version,
    parse_version,
)
from version import APP_VERSION, GITHUB_OWNER, GITHUB_REPO


def make_split_test_pixmap(width: int = 400, height: int = 300) -> QPixmap:
    """Create a synthetic test image: left half solid red, right half solid blue."""
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    painter.fillRect(0, 0, width // 2, height, QColor(220, 30, 30))
    painter.fillRect(width // 2, 0, width - width // 2, height, QColor(30, 60, 220))
    painter.end()
    return QPixmap.fromImage(img)


class SnapMarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp_autosave = tempfile.TemporaryDirectory()
        self.window = MainWindow()
        self.window.set_auto_save_dir(self._tmp_autosave.name, persist=False)
        self.window.set_auto_save_enabled(True, persist=False)
        self.scene: AnnotationScene = self.window.scene
        self.window.load_pixmap(make_split_test_pixmap(400, 300))

    def tearDown(self) -> None:
        self.window.close()
        self._tmp_autosave.cleanup()

    def test_shapes_are_independent_objects_and_transparent_fill(self) -> None:
        rect_item = RectAnnotationItem(QRectF(20, 20, 120, 80), QColor("#22c55e"), 4)
        ellipse_item = EllipseAnnotationItem(QRectF(220, 40, 100, 100), QColor("#eab308"), 4)
        arrow_item = ArrowAnnotationItem(QPointF(50, 200), QPointF(260, 220), QColor("#ffffff"), 5)

        self.scene.undo_stack.push(AddItemCommand(self.scene, rect_item, "Add Rect"))
        self.scene.undo_stack.push(AddItemCommand(self.scene, ellipse_item, "Add Ellipse"))
        self.scene.undo_stack.push(AddItemCommand(self.scene, arrow_item, "Add Arrow"))

        self.assertEqual(len(self.scene.annotation_items()), 3)

        # Render clean image and verify interior of rectangle still shows underlying red screenshot
        rendered = self.scene.render_clean_image()
        center_px = rendered.pixelColor(80, 60)
        self.assertGreater(center_px.red(), 200)
        self.assertLess(center_px.green(), 60)

        # Verify border of rectangle has green stroke
        border_px = rendered.pixelColor(20, 60)
        self.assertGreater(border_px.green(), 150)

    def test_dynamic_blur_recalculates_on_move_resize_and_mode_switch(self) -> None:
        # Place blur box inside the RED left half
        blur = BlurAnnotationItem(QRectF(30, 30, 80, 80), blur_intensity=10, blur_mode="pixelate")
        self.scene.undo_stack.push(AddItemCommand(self.scene, blur, "Add Blur"))

        img1 = self.scene.render_clean_image()
        px_red_zone = img1.pixelColor(70, 70)
        self.assertGreater(px_red_zone.red(), 180)
        self.assertLess(px_red_zone.blue(), 60)

        # Move the blur box into the BLUE right half — must dynamically sample blue pixels!
        blur.setPos(QPointF(260, 30))
        img2 = self.scene.render_clean_image()
        px_blue_zone = img2.pixelColor(300, 70)
        self.assertGreater(px_blue_zone.blue(), 180)
        self.assertLess(px_blue_zone.red(), 60)

        # Resize across the red/blue boundary and switch to Gaussian blur
        blur.set_scene_rect(QRectF(160, 40, 80, 80))
        blur.set_annotation_property("blur_mode", "gaussian")
        blur.set_annotation_property("blur_intensity", 16)
        img3 = self.scene.render_clean_image()
        # Seam at x=200 should now be smoothly blended (both red and blue channels present)
        seam_px = img3.pixelColor(200, 80)
        self.assertGreater(seam_px.red(), 60)
        self.assertGreater(seam_px.blue(), 60)

    def test_text_editing_and_undo_redo_and_clear_all(self) -> None:
        text_item = TextAnnotationItem(
            pos=QPointF(40, 120),
            color=QColor("#ffffff"),
            font_size=24,
            text="Initial Note",
            is_new=True,
        )
        self.scene.addItem(text_item)
        text_item.begin_editing()
        self.assertTrue(text_item.is_editing)
        text_item.setPlainText("Updated Note")
        text_item.finish_editing()
        self.assertFalse(text_item.is_editing)
        self.assertEqual(len(self.scene.annotation_items()), 1)

        # Re-edit existing text
        text_item.begin_editing()
        text_item.setPlainText("Final Note")
        text_item.finish_editing()
        self.assertEqual(text_item.toPlainText(), "Final Note")

        # Undo text edit -> back to "Updated Note"
        self.scene.undo_stack.undo()
        self.assertEqual(text_item.toPlainText(), "Updated Note")

        # Redo -> "Final Note"
        self.scene.undo_stack.redo()
        self.assertEqual(text_item.toPlainText(), "Final Note")

        # Clear all -> 0 items; undo clear all -> restored!
        self.scene.clear_all_annotations()
        self.assertEqual(len(self.scene.annotation_items()), 0)
        self.scene.undo_stack.undo()
        self.assertEqual(len(self.scene.annotation_items()), 1)

    def test_export_deselects_handles_and_copies_png_to_clipboard(self) -> None:
        rect_item = RectAnnotationItem(QRectF(20, 20, 100, 80), QColor("#ef4444"), 4)
        self.scene.undo_stack.push(AddItemCommand(self.scene, rect_item, "Add Rect"))
        rect_item.setSelected(True)
        self.assertEqual(len(self.scene.selectedItems()), 1)

        # Export via copy_to_clipboard must auto-deselect active bounding boxes/handles
        ok = self.window.copy_to_clipboard()
        self.assertTrue(ok)
        self.assertEqual(len(self.scene.selectedItems()), 0)

        # Verify clipboard received PNG bytes and valid image
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        self.assertTrue(mime.hasImage())
        self.assertTrue(mime.hasFormat("image/png"))
        png_bytes = bytes(mime.data("image/png"))
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        # Verify timestamped filename format
        fname = self.window.default_export_filename()
        self.assertRegex(fname, r"^screenshot_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.png$")

    def test_delete_selected_and_undo(self) -> None:
        r1 = RectAnnotationItem(QRectF(10, 10, 60, 60), QColor("#ef4444"), 3)
        r2 = EllipseAnnotationItem(QRectF(90, 10, 60, 60), QColor("#38bdf8"), 3)
        self.scene.undo_stack.push(AddItemCommand(self.scene, r1, "Add R1"))
        self.scene.undo_stack.push(AddItemCommand(self.scene, r2, "Add R2"))

        r1.setSelected(True)
        deleted = self.scene.delete_selected()
        self.assertTrue(deleted)
        self.assertEqual(len(self.scene.annotation_items()), 1)

        self.scene.undo_stack.undo()
        self.assertEqual(len(self.scene.annotation_items()), 2)

    def test_crop_overlay_hidpi_mapping(self) -> None:
        # Simulate 2x HiDPI desktop (logical 200x150 -> physical 400x300)
        desktop = make_split_test_pixmap(400, 300)
        desktop.setDevicePixelRatio(2.0)
        overlay = CropOverlay(desktop, QRect(0, 0, 200, 150), dpr=2.0)

        phys = overlay._logical_to_physical_rect(QRect(10, 20, 50, 40))
        self.assertEqual(phys, QRect(20, 40, 100, 80))

        # Verify QPixmap.copy(phys) returns exact physical pixel dimensions
        cropped = desktop.copy(phys)
        cropped.setDevicePixelRatio(1.0)
        self.assertEqual(cropped.width(), 100)
        self.assertEqual(cropped.height(), 80)
        overlay.close()

    def test_customizable_capture_shortcut_and_win32_parsing(self) -> None:
        # Default replaces Windows Print Screen key cleanly
        self.assertEqual(DEFAULT_CAPTURE_SHORTCUT, "Print")
        self.assertEqual(format_shortcut_label("Print"), "Print Screen")
        self.assertEqual(format_shortcut_label("Alt+S"), "Alt+S")

        # Verify Win32 modifier & VK code mapping including Print Screen (VK_SNAPSHOT)
        self.assertEqual(parse_sequence_for_win32("Print"), (0, VK_SNAPSHOT))
        self.assertEqual(parse_sequence_for_win32("Alt+S"), (MOD_ALT, 0x53))
        self.assertEqual(parse_sequence_for_win32("Alt+A"), (MOD_ALT, 0x41))
        self.assertEqual(parse_sequence_for_win32("F9"), (0, 0x78))

        # Verify Print Screen label and custom shortcut update cleanly
        self.window._apply_capture_shortcut("Print", global_enabled=False, persist=False, notify=False)
        self.assertEqual(self.window.btn_shortcut.text(), "Hotkey: Print Screen")

        self.window._apply_capture_shortcut("Alt+A", global_enabled=False, persist=False, notify=False)
        self.assertEqual(self.window.btn_shortcut.text(), "Hotkey: Alt+A")
        self.assertEqual(
            self.window._act_capture_region.shortcut().toString(),
            "Alt+A",
        )

    def test_updater_version_comparison_and_safe_zip_apply(self) -> None:
        self.assertEqual(GITHUB_OWNER, "Habeeb86")
        self.assertEqual(GITHUB_REPO, "snapmark")
        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertTrue(is_newer_version("1.0.1", "1.0.0"))
        self.assertTrue(is_newer_version("v1.2.0", "1.1.9"))
        self.assertFalse(is_newer_version("1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("0.9.9", "1.0.0"))
        self.assertEqual(extract_version_from_source('APP_VERSION = "2.1.0"\n'), "2.1.0")

        # Verify in-place zip update replaces app files while preserving .venv
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / "installed_app"
            (app_dir / ".venv").mkdir(parents=True)
            (app_dir / ".venv" / "marker.txt").write_text("keep-me", encoding="utf-8")
            (app_dir / "main.py").write_text("# old main", encoding="utf-8")
            (app_dir / "version.py").write_text('APP_VERSION = "1.0.0"\n', encoding="utf-8")

            upd_zip = root / "update.zip"
            with zipfile.ZipFile(upd_zip, "w") as zf:
                zf.writestr("snapmark-main/main.py", "# new main")
                zf.writestr("snapmark-main/version.py", 'APP_VERSION = "1.1.0"\n')
                zf.writestr("snapmark-main/.venv/bad.txt", "should-not-copy")

            updated = apply_update_from_zip(upd_zip, app_dir)
            self.assertIn("main.py", updated)
            self.assertIn("version.py", updated)
            self.assertEqual((app_dir / "main.py").read_text(encoding="utf-8"), "# new main")
            self.assertEqual(
                extract_version_from_source((app_dir / "version.py").read_text(encoding="utf-8")),
                "1.1.0",
            )
            # .venv preserved and untouched
            self.assertEqual((app_dir / ".venv" / "marker.txt").read_text(encoding="utf-8"), "keep-me")
            self.assertFalse((app_dir / ".venv" / "bad.txt").exists())

    def test_ocr_panel_display_copy_and_filename(self) -> None:
        sample = OcrResultData(
            text="Line 1: SnapMark\nLine 2: Hello",
            lines=["Line 1: SnapMark", "Line 2: Hello"],
            language="en-US",
            available_languages=[{"tag": "en-US", "name": "English (United States)"}],
        )
        self.window.ocr_panel.setVisible(True)
        self.window._on_ocr_finished(sample)

        self.assertEqual(self.window.ocr_text_edit.toPlainText(), sample.text)
        self.assertIn("2 line(s)", self.window.lbl_ocr_status.text())
        self.assertTrue(self.window.copy_ocr_text())
        self.assertEqual(QApplication.clipboard().text(), sample.text)
        self.assertRegex(
            self.window.default_ocr_filename(),
            r"^ocr_text_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.txt$",
        )

    def test_close_to_tray_hides_window_instead_of_quitting(self) -> None:
        from PyQt6.QtGui import QCloseEvent

        class DummyTray:
            def __init__(self) -> None:
                self.messages: list[tuple[str, str]] = []
                self.hidden = False

            def isVisible(self) -> bool:
                return not self.hidden

            def showMessage(self, title: str, msg: str, *_args) -> None:
                self.messages.append((title, msg))

            def hide(self) -> None:
                self.hidden = True

        dummy_tray = DummyTray()
        self.window._tray = dummy_tray  # type: ignore[assignment]
        self.window.show()

        # Normal window close (X button) -> must ignore close event and hide to tray!
        ev1 = QCloseEvent()
        self.window.closeEvent(ev1)
        self.assertFalse(ev1.isAccepted())
        self.assertTrue(self.window.isHidden())
        self.assertEqual(len(dummy_tray.messages), 1)

        # Force quit (from tray -> Quit SnapMark) -> must accept close event and clean up tray!
        self.window._force_quit = True
        ev2 = QCloseEvent()
        self.window.closeEvent(ev2)
        self.assertTrue(ev2.isAccepted())
        self.assertTrue(dummy_tray.hidden)

    def test_f9_capture_reentrancy_and_overlay_cleanup(self) -> None:
        # Simulate F9 double-fire: second call while _capturing=True must be ignored
        self.window.set_capture_shortcut("F9", global_enabled=False)
        self.window.start_region_capture()
        self.assertTrue(self.window._capturing)

        # Calling start_region_capture() again immediately must NOT break lock or launch twice
        self.window.start_region_capture()
        self.assertTrue(self.window._capturing)

        # Simulate overlay opening and being closed externally (e.g., Alt+F4 / Esc)
        desktop = make_split_test_pixmap(400, 300)
        overlay = CropOverlay(desktop, QRect(0, 0, 400, 300), dpr=1.0)
        self.window._overlay = overlay
        overlay.captureCancelled.connect(self.window._on_capture_cancelled)
        overlay.close()

        # Lock and overlay reference must be cleanly released so future captures work
        self.assertIsNone(self.window._overlay)
        self.assertFalse(self.window._capturing)

    def test_thai_ocr_default_and_line_grouping(self) -> None:
        self.assertEqual(DEFAULT_OCR_LANGUAGE, "th+en")
        self.assertTrue(has_rapidocr())

        # Verify horizontal boxes on same baseline merge left-to-right into one line
        boxes = [
            [[200, 10], [320, 10], [320, 40], [200, 40]],  # right word on line 1
            [[20, 12], [180, 12], [180, 42], [20, 42]],    # left word on line 1
            [[20, 80], [300, 80], [300, 110], [20, 110]],  # line 2
        ]
        txts = ["SnapMark", "สวัสดี", "ทดสอบภาษาไทย 2026"]
        lines = group_boxes_into_lines(boxes, txts)
        self.assertEqual(lines, ["สวัสดี SnapMark", "ทดสอบภาษาไทย 2026"])

    def test_auto_copy_on_capture_and_manual_recopy_after_annotation(self) -> None:
        cb = QApplication.clipboard()
        cb.clear()

        # Simulate region capture completing -> clipboard must immediately receive PNG for Ctrl+V
        captured_pix = make_split_test_pixmap(320, 200)
        self.window._on_region_captured(captured_pix)
        mime = cb.mimeData()
        self.assertTrue(mime.hasImage())
        self.assertTrue(mime.hasFormat("image/png"))
        before_bytes = bytes(mime.data("image/png"))

        # Adding an annotation must NOT silently overwrite clipboard until user clicks Copy
        rect_item = RectAnnotationItem(QRectF(20, 20, 120, 80), QColor("#22c55e"), 5)
        self.scene.undo_stack.push(AddItemCommand(self.scene, rect_item, "Add Rect"))
        self.assertEqual(bytes(cb.mimeData().data("image/png")), before_bytes)

        # Clicking Copy to Clipboard updates clipboard with the annotated PNG
        self.assertTrue(self.window.copy_to_clipboard())
        after_bytes = bytes(cb.mimeData().data("image/png"))
        self.assertNotEqual(after_bytes, before_bytes)

    def test_translation_panel_chunking_copy_and_languages(self) -> None:
        self.assertEqual(DEFAULT_TARGET_LANGUAGE, "th")
        codes = [code for code, _ in TARGET_LANGUAGES]
        self.assertIn("th", codes)
        self.assertIn("en", codes)
        self.assertIn("ja", codes)
        self.assertIn("zh-CN", codes)

        # Verify chunk splitter preserves content cleanly
        long_text = "\n".join(f"Line {i}: Hello world" for i in range(50))
        chunks = split_text_chunks(long_text, max_chars=200)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("".join(chunks), long_text)

        # Verify translation UI update, copy, and timestamped filename
        res = TranslateResult(
            translated_text="สวัสดี SnapMark",
            source_lang="en",
            target_lang="th",
        )
        self.window._on_translation_finished(res)
        self.assertEqual(self.window.translate_text_edit.toPlainText(), "สวัสดี SnapMark")
        self.assertIn("en → th", self.window.lbl_translate_status.text())
        self.assertTrue(self.window.copy_translated_text())
        self.assertEqual(QApplication.clipboard().text(), "สวัสดี SnapMark")
        self.assertRegex(
            self.window.default_translation_filename(),
            r"^translated_[A-Za-z-]+_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.txt$",
        )

    def test_straight_line_item_and_separate_shape_buttons(self) -> None:
        # Each shape/symbol tool has its own separate 1-click button on the left tool rail
        shape_buttons = [
            self.window._tool_buttons[t]
            for t in (Tool.RECT, Tool.ELLIPSE, Tool.ARROW, Tool.LINE)
        ]
        self.assertEqual(len(set(id(b) for b in shape_buttons)), 4)

        # Selecting Tool.LINE checks the dedicated Line button
        self.scene.set_tool(Tool.LINE)
        self.assertTrue(self.window._tool_buttons[Tool.LINE].isChecked())
        self.assertFalse(self.window._tool_buttons[Tool.ARROW].isChecked())

        # Create a horizontal green straight line across y=150 (from x=40 to x=240)
        line = LineAnnotationItem(QPointF(40, 150), QPointF(240, 150), QColor("#22c55e"), 6)
        self.scene.undo_stack.push(AddItemCommand(self.scene, line, "Add Line"))
        self.assertEqual(line.annotation_kind, "line")

        # Render clean PNG: midpoint (140, 150) is green; above tip (232, 136) has NO arrowhead!
        img = self.scene.render_clean_image()
        mid_px = img.pixelColor(140, 150)
        above_tip_px = img.pixelColor(232, 136)
        self.assertGreater(mid_px.green(), 150)
        self.assertLess(above_tip_px.green(), 100)  # no arrowhead wing above the line!

        # Verify endpoint state adjustment & undo/redo
        old_state = line.get_geometry_state()
        line.set_scene_endpoints(QPointF(40, 150), QPointF(300, 150))
        self.scene.record_geometry_change(line, old_state, line.get_geometry_state())
        self.assertEqual(line.scene_endpoints()[1], QPointF(300, 150))
        self.scene.undo_stack.undo()
        self.assertEqual(line.scene_endpoints()[1], QPointF(240, 150))

    def test_emoji_sticker_picker_resize_and_undo(self) -> None:
        # Select an emoji via the toolbar picker -> activates Tool.EMOJI & updates button label
        self.window._select_emoji("🚀")
        self.assertEqual(self.scene.tool, Tool.EMOJI)
        self.assertEqual(self.scene.emoji, "🚀")
        self.assertEqual(self.window.btn_emoji.text(), "🚀 ▾")
        self.assertTrue(self.window.btn_emoji.isChecked())

        # Create independent EmojiAnnotationItem, resize via geometry state, swap emoji, undo
        em_item = EmojiAnnotationItem(QRectF(80, 60, 64, 64), "🚀")
        self.scene.undo_stack.push(AddItemCommand(self.scene, em_item, "Add Emoji"))
        self.assertEqual(em_item.annotation_kind, "emoji")
        self.assertEqual(em_item.emoji, "🚀")

        # Resize via set_scene_rect and verify undoable geometry change
        old_rect = em_item.get_geometry_state()
        em_item.set_scene_rect(QRectF(80, 60, 120, 120))
        self.scene.record_geometry_change(em_item, old_rect, em_item.get_geometry_state())
        self.assertEqual(em_item.scene_rect().width(), 120.0)
        self.scene.undo_stack.undo()
        self.assertEqual(em_item.scene_rect().width(), 64.0)

        # Swapping emoji while selected updates item cleanly and is undoable
        em_item.setSelected(True)
        self.scene.set_emoji("✅", apply_to_selection=True)
        self.assertEqual(em_item.emoji, "✅")
        self.scene.undo_stack.undo()
        self.assertEqual(em_item.emoji, "🚀")

        # Clean export auto-deselects emoji handles
        out = self.scene.render_clean_image()
        self.assertFalse(out.isNull())
        self.assertEqual(len(self.scene.selectedItems()), 0)

    def test_zoom_aware_resize_handles_for_all_symbols_and_text(self) -> None:
        # Zoom out to 0.5x and verify handles scale up in scene units so they remain easy to grab
        self.window.view.set_zoom(0.5)

        rect = RectAnnotationItem(QRectF(50, 50, 120, 80), QColor("#ef4444"), 4)
        arrow = ArrowAnnotationItem(QPointF(50, 200), QPointF(220, 200), QColor("#38bdf8"), 4)
        text = TextAnnotationItem(QPointF(100, 100), QColor("#ffffff"), font_size=24, text="Resizable")

        for it in (rect, arrow, text):
            self.scene.undo_stack.push(AddItemCommand(self.scene, it, "Add"))
            it.setSelected(True)

        # Corner handle of rect at bottom-right (170, 130) must be easily hit even slightly offset
        self.assertTrue(rect.has_handle_at_scene_pos(QPointF(170, 130)))
        self.assertTrue(rect.has_handle_at_scene_pos(QPointF(182, 142)))
        # Endpoint handle of arrow at p2 (220, 200) must be hit cleanly
        self.assertTrue(arrow.has_handle_at_scene_pos(QPointF(220, 200)))
        # Text item now has an interactive bottom-right resize handle
        br_scene = text.mapToScene(text._resize_handle_rect().center())
        self.assertTrue(text.has_handle_at_scene_pos(br_scene))

    def test_single_instance_guard_blocks_duplicate_and_notifies_primary(self) -> None:
        server_name = f"SnapMark_Test_Lock_{os.getpid()}"
        activated: list[bool] = []

        g1 = SingleInstanceGuard(server_name=server_name)
        g2 = SingleInstanceGuard(server_name=server_name)
        try:
            self.assertTrue(g1.acquire(on_activate=lambda: activated.append(True)))
            # Second launch must detect existing instance, send SHOW, and return False
            self.assertFalse(g2.acquire())
            QApplication.processEvents()
            self.assertEqual(activated, [True])
        finally:
            g1.release()
            g2.release()

        # After release, a new instance can acquire cleanly
        g3 = SingleInstanceGuard(server_name=server_name)
        try:
            self.assertTrue(g3.acquire())
        finally:
            g3.release()

    def test_light_and_dark_theme_switching(self) -> None:
        # Switch to Light theme
        self.window.set_theme("light", persist=False)
        self.assertEqual(self.window._theme, "light")
        self.assertEqual(self.window.btn_theme.text(), "🌙 Dark")
        self.assertEqual(self.window.view.backgroundBrush().color().name().lower(), "#e2e8f0")

        # Switch back to Dark theme
        self.window.set_theme("dark", persist=False)
        self.assertEqual(self.window._theme, "dark")
        self.assertEqual(self.window.btn_theme.text(), "☀ Light")
        self.assertEqual(self.window.view.backgroundBrush().color().name().lower(), "#0f172a")

    def test_auto_save_capture_history_and_annotated_companion(self) -> None:
        # Capture #1 auto-saves a timestamped PNG to auto_save_dir
        pix1 = make_split_test_pixmap(320, 200)
        self.window._on_region_captured(pix1)
        p1 = self.window._current_autosave_path
        self.assertIsNotNone(p1)
        self.assertTrue(p1.is_file())
        self.assertRegex(p1.name, r"^screenshot_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.png$")

        # Capture #2 within the same second creates a unique non-overwriting file
        self.window._on_region_captured(pix1)
        p2 = self.window._current_autosave_path
        self.assertIsNotNone(p2)
        self.assertNotEqual(p1, p2)
        self.assertTrue(p2.is_file())

        # Adding an annotation and clicking Copy also saves a companion *_annotated.png
        rect = RectAnnotationItem(QRectF(20, 20, 100, 70), QColor("#22c55e"), 4)
        self.scene.undo_stack.push(AddItemCommand(self.scene, rect, "Add Rect"))
        self.assertTrue(self.window.copy_to_clipboard(silent=False))
        annotated_path = p2.with_name(f"{p2.stem}_annotated.png")
        self.assertTrue(annotated_path.is_file())

        # Recent captures list returns PNGs newest-first
        recent = self.window.list_recent_captures(limit=8)
        self.assertGreaterEqual(len(recent), 3)

        # Disabling Auto-Save prevents saving new files
        self.window.set_auto_save_enabled(False, persist=False)
        self.assertIsNone(self.window.auto_save_capture(pix1))


if __name__ == "__main__":
    unittest.main()
