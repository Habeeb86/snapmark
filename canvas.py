"""
Interactive object-based annotation canvas (AnnotationScene & AnnotationView).

Manages the base screenshot layer, tool state, smooth live-preview drawing,
object selection/manipulation, undo/redo history, zooming, and clean PNG export.
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Any

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QUndoStack,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QGraphicsView,
)

from commands import (
    AddItemCommand,
    DeleteItemsCommand,
    GeometryChangeCommand,
    MoveItemsCommand,
    PropertyChangeCommand,
    TextEditCommand,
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


class Tool(str, Enum):
    SELECT = "select"
    RECT = "rect"
    ELLIPSE = "ellipse"
    ARROW = "arrow"
    LINE = "line"
    TEXT = "text"
    EMOJI = "emoji"
    BLUR = "blur"


class AnnotationScene(QGraphicsScene):
    """
    Object-based QGraphicsScene that keeps the base screenshot separate from
    independent vector/text/blur annotation items.
    """

    toolChanged = pyqtSignal(object)
    selectionPropertiesChanged = pyqtSignal(dict)
    annotationCountChanged = pyqtSignal(int)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.undo_stack = QUndoStack(self)
        self.undo_stack.indexChanged.connect(self._emit_annotation_count)

        self._base_image = QImage()
        self._base_pixmap_item: QGraphicsPixmapItem | None = None

        self._tool = Tool.SELECT
        self._color = QColor("#ef4444")
        self._stroke_width = 4
        self._font_size = 24
        self._blur_intensity = 12
        self._blur_mode = "pixelate"
        self._emoji = "🔥"
        self._emoji_dragged = False

        # Live drawing state
        self._drawing = False
        self._draw_start = QPointF()
        self._preview_item: QGraphicsItem | None = None

        self.selectionChanged.connect(self._on_selection_changed)

    # ---- Base screenshot management ----

    @property
    def base_image(self) -> QImage:
        return self._base_image

    def has_image(self) -> bool:
        return not self._base_image.isNull()

    def set_base_pixmap(self, pixmap: QPixmap) -> None:
        """Load a new screenshot onto the canvas and reset annotations/history."""
        self.finish_active_text_editing()
        self.undo_stack.clear()
        self.clear()
        self._preview_item = None
        self._drawing = False

        if pixmap.isNull():
            self._base_image = QImage()
            self._base_pixmap_item = None
            self.setSceneRect(QRectF())
            self._emit_annotation_count()
            return

        # Normalize DPR to 1.0 so 1 scene unit == 1 output pixel
        normalized = QPixmap(pixmap)
        normalized.setDevicePixelRatio(1.0)
        self._base_image = normalized.toImage().convertToFormat(QImage.Format.Format_ARGB32)

        self._base_pixmap_item = QGraphicsPixmapItem(normalized)
        self._base_pixmap_item.setZValue(-1000.0)
        self._base_pixmap_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self._base_pixmap_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self._base_pixmap_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.addItem(self._base_pixmap_item)

        self.setSceneRect(
            QRectF(0.0, 0.0, float(normalized.width()), float(normalized.height()))
        )
        self._emit_annotation_count()

    def annotation_items(self) -> list[QGraphicsItem]:
        """Return all annotation items currently in the scene (excluding base screenshot)."""
        return [
            item
            for item in self.items()
            if item is not self._base_pixmap_item and item is not self._preview_item
        ]

    def _emit_annotation_count(self, *_args: Any) -> None:
        self.annotationCountChanged.emit(len(self.annotation_items()))

    # ---- Tool & styling state ----

    @property
    def tool(self) -> Tool:
        return self._tool

    def set_tool(self, tool: Tool) -> None:
        if self._tool == tool:
            return
        self.finish_active_text_editing()
        self._tool = tool
        if tool != Tool.SELECT:
            self.clearSelection()
        self.toolChanged.emit(tool)

    @property
    def color(self) -> QColor:
        return QColor(self._color)

    @property
    def stroke_width(self) -> int:
        return self._stroke_width

    @property
    def font_size(self) -> int:
        return self._font_size

    @property
    def blur_intensity(self) -> int:
        return self._blur_intensity

    @property
    def blur_mode(self) -> str:
        return self._blur_mode

    @property
    def emoji(self) -> str:
        return self._emoji

    def set_emoji(self, emoji: str, apply_to_selection: bool = True) -> None:
        cleaned = emoji.strip()
        if not cleaned:
            return
        self._emoji = cleaned
        if apply_to_selection:
            self._apply_property_to_selection("emoji", cleaned, "Change Emoji")

    def set_color(self, color: QColor, apply_to_selection: bool = True) -> None:
        self._color = QColor(color)
        if apply_to_selection:
            self._apply_property_to_selection("color", QColor(color), "Change Color")

    def set_stroke_width(self, width: int, apply_to_selection: bool = True) -> None:
        self._stroke_width = max(1, min(30, int(width)))
        if apply_to_selection:
            self._apply_property_to_selection(
                "stroke_width", self._stroke_width, "Change Stroke Width"
            )

    def set_font_size(self, size: int, apply_to_selection: bool = True) -> None:
        self._font_size = max(10, min(96, int(size)))
        if apply_to_selection:
            self._apply_property_to_selection(
                "font_size", self._font_size, "Change Font Size"
            )

    def set_blur_intensity(self, intensity: int, apply_to_selection: bool = True) -> None:
        self._blur_intensity = max(2, min(40, int(intensity)))
        if apply_to_selection:
            self._apply_property_to_selection(
                "blur_intensity", self._blur_intensity, "Change Blur Intensity"
            )

    def set_blur_mode(self, mode: str, apply_to_selection: bool = True) -> None:
        if mode not in ("pixelate", "gaussian"):
            return
        self._blur_mode = mode
        if apply_to_selection:
            self._apply_property_to_selection("blur_mode", mode, "Change Blur Mode")

    def _apply_property_to_selection(
        self, prop_name: str, new_value: Any, description: str
    ) -> None:
        selected = [
            item
            for item in self.selectedItems()
            if hasattr(item, "get_annotation_property")
            and item.get_annotation_property(prop_name) is not None
        ]
        if not selected:
            return
        old_values = [item.get_annotation_property(prop_name) for item in selected]
        if all(old == new_value for old in old_values):
            return
        self.undo_stack.push(
            PropertyChangeCommand(
                selected,
                prop_name,
                old_values,
                new_value,
                on_applied=self._on_selection_changed,
                description=description,
            )
        )

    def _on_selection_changed(self) -> None:
        selected = self.selectedItems()
        if not selected:
            return
        item = selected[0]
        if not hasattr(item, "get_annotation_property"):
            return
        props: dict[str, Any] = {"kind": getattr(item, "annotation_kind", "generic")}
        for key in ("color", "stroke_width", "font_size", "blur_intensity", "blur_mode"):
            val = item.get_annotation_property(key)
            if val is not None:
                props[key] = val
        self.selectionPropertiesChanged.emit(props)

    # ---- Inline text helpers ----

    def active_text_editor(self) -> TextAnnotationItem | None:
        for item in self.annotation_items():
            if isinstance(item, TextAnnotationItem) and item.is_editing:
                return item
        return None

    def finish_active_text_editing(self) -> None:
        editor = self.active_text_editor()
        if editor is not None:
            editor.finish_editing()

    def commit_new_text_item(self, item: TextAnnotationItem) -> None:
        """Register a freshly created and non-empty text item on the undo stack."""
        if item.scene() is self:
            self.removeItem(item)
        self.undo_stack.push(AddItemCommand(self, item, "Add Text"))
        self._emit_annotation_count()

    # ---- Undo hooks called by annotation items ----

    def record_moves(self, moves: list[tuple[QGraphicsItem, QPointF, QPointF]]) -> None:
        self.undo_stack.push(MoveItemsCommand(moves))

    def record_geometry_change(self, item: Any, old_state: Any, new_state: Any) -> None:
        self.undo_stack.push(GeometryChangeCommand(item, old_state, new_state))

    def record_text_edit(
        self, item: TextAnnotationItem, old_text: str, new_text: str
    ) -> None:
        self.undo_stack.push(TextEditCommand(item, old_text, new_text))

    def record_property_change(
        self,
        item: Any,
        prop_name: str,
        old_val: Any,
        new_val: Any,
        description: str = "Change Property",
    ) -> None:
        self.undo_stack.push(
            PropertyChangeCommand(
                [item],
                prop_name,
                [old_val],
                new_val,
                on_applied=self._on_selection_changed,
                description=description,
            )
        )

    # ---- Deletion & Clear All ----

    def delete_items(self, items: list[QGraphicsItem], description: str = "Delete Annotation") -> None:
        valid = [it for it in items if it is not self._base_pixmap_item and it.scene() is self]
        if not valid:
            return
        self.undo_stack.push(DeleteItemsCommand(self, valid, description))
        self._emit_annotation_count()

    def delete_selected(self) -> bool:
        """Delete currently selected items unless inline text editing is active."""
        if self.active_text_editor() is not None:
            return False
        selected = [it for it in self.selectedItems() if it is not self._base_pixmap_item]
        if not selected:
            return False
        self.delete_items(selected, "Delete Selection")
        return True

    def clear_all_annotations(self) -> None:
        """Undoably remove all annotations while preserving the base screenshot."""
        self.finish_active_text_editing()
        items = self.annotation_items()
        if not items:
            return
        self.delete_items(items, "Clear All Annotations")

    # ---- Clean export rendering ----

    def render_clean_image(self) -> QImage:
        """
        Deselect all objects, commit any active text edit, and render a clean
        full-resolution QImage without bounding boxes or resize handles.
        """
        if self._base_image.isNull():
            return QImage()

        self.finish_active_text_editing()
        self.clearSelection()

        rect = self.sceneRect()
        w = max(1, int(round(rect.width())))
        h = max(1, int(round(rect.height())))

        out = QImage(w, h, QImage.Format.Format_ARGB32)
        out.fill(Qt.GlobalColor.transparent)

        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.render(painter, QRectF(0.0, 0.0, float(w), float(h)), rect)
        painter.end()
        return out

    # ---- Mouse interaction for drawing tools ----

    def _constrained_rect(self, start: QPointF, current: QPointF, square: bool) -> QRectF:
        dx = current.x() - start.x()
        dy = current.y() - start.y()
        if square:
            side = max(abs(dx), abs(dy))
            dx = math.copysign(side, dx) if dx != 0 else side
            dy = math.copysign(side, dy) if dy != 0 else side
        return QRectF(start, QPointF(start.x() + dx, start.y() + dy)).normalized()

    def _constrained_arrow_end(self, start: QPointF, current: QPointF, snap: bool) -> QPointF:
        if not snap:
            return current
        dx = current.x() - start.x()
        dy = current.y() - start.y()
        length = math.hypot(dx, dy)
        if length < 1e-3:
            return current
        angle = math.atan2(dy, dx)
        step = math.radians(15.0)
        snapped = round(angle / step) * step
        return QPointF(start.x() + math.cos(snapped) * length, start.y() + math.sin(snapped) * length)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self.has_image():
            super().mousePressEvent(event)
            return

        # If actively editing a text item and clicking inside it, let QGraphicsTextItem handle cursor
        active_editor = self.active_text_editor()
        if active_editor is not None:
            clicked_items = self.items(event.scenePos())
            if active_editor in clicked_items:
                super().mousePressEvent(event)
                return
            # Clicking outside finishes editing first
            active_editor.finish_editing()

        if self._tool == Tool.SELECT or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        sp = event.scenePos()

        # Even while a drawing tool is active, clicking a resize handle of an
        # already-selected item immediately resizes that item instead of drawing over it.
        for sel_item in list(self.selectedItems()):
            if hasattr(sel_item, "has_handle_at_scene_pos") and sel_item.has_handle_at_scene_pos(sp):
                super().mousePressEvent(event)
                return

        if self._tool == Tool.TEXT:
            # Clicking an existing text item re-opens inline editing
            for item in self.items(sp):
                if isinstance(item, TextAnnotationItem):
                    self.clearSelection()
                    item.setSelected(True)
                    item.begin_editing()
                    event.accept()
                    return

            # Otherwise create a new inline text object right at click position
            self.clearSelection()
            text_item = TextAnnotationItem(
                pos=sp,
                color=self._color,
                font_size=self._font_size,
                text="",
                is_new=True,
            )
            self.addItem(text_item)
            text_item.setSelected(True)
            text_item.begin_editing()
            event.accept()
            return

        # Shape / Arrow / Blur live preview start
        self.clearSelection()
        self._drawing = True
        self._draw_start = sp
        init_rect = QRectF(sp.x(), sp.y(), 1.0, 1.0)

        if self._tool == Tool.RECT:
            self._preview_item = RectAnnotationItem(init_rect, self._color, self._stroke_width)
        elif self._tool == Tool.ELLIPSE:
            self._preview_item = EllipseAnnotationItem(init_rect, self._color, self._stroke_width)
        elif self._tool == Tool.ARROW:
            self._preview_item = ArrowAnnotationItem(sp, sp, self._color, self._stroke_width)
        elif self._tool == Tool.LINE:
            self._preview_item = LineAnnotationItem(sp, sp, self._color, self._stroke_width)
        elif self._tool == Tool.EMOJI:
            self._emoji_dragged = False
            default_side = 64.0
            stamp_rect = QRectF(
                sp.x() - default_side / 2.0,
                sp.y() - default_side / 2.0,
                default_side,
                default_side,
            )
            self._preview_item = EmojiAnnotationItem(stamp_rect, self._emoji)
        elif self._tool == Tool.BLUR:
            blur_item = BlurAnnotationItem(init_rect, self._blur_intensity, self._blur_mode)
            blur_item.set_preview_outline(True)
            self._preview_item = blur_item
        else:
            self._drawing = False
            return

        self.addItem(self._preview_item)
        if isinstance(self._preview_item, BlurAnnotationItem):
            self._preview_item.recalculate_blur()
        event.accept()

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._drawing and self._preview_item is not None:
            sp = event.scenePos()
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

            if isinstance(self._preview_item, ArrowAnnotationItem):
                end_pt = self._constrained_arrow_end(self._draw_start, sp, shift)
                self._preview_item.set_scene_endpoints(self._draw_start, end_pt)
            elif isinstance(self._preview_item, EmojiAnnotationItem):
                dist = math.hypot(sp.x() - self._draw_start.x(), sp.y() - self._draw_start.y())
                if dist >= 8.0:
                    self._emoji_dragged = True
                    rect = self._constrained_rect(self._draw_start, sp, square=True)
                    self._preview_item.set_scene_rect(rect)
            elif isinstance(
                self._preview_item, (RectAnnotationItem, EllipseAnnotationItem, BlurAnnotationItem)
            ):
                rect = self._constrained_rect(self._draw_start, sp, shift)
                self._preview_item.set_scene_rect(rect)
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._drawing and event.button() == Qt.MouseButton.LeftButton:
            self._drawing = False
            item = self._preview_item
            self._preview_item = None

            if item is not None:
                # Determine if drag was large enough to keep
                keep = False
                if isinstance(item, ArrowAnnotationItem):
                    p1, p2 = item.scene_endpoints()
                    keep = math.hypot(p2.x() - p1.x(), p2.y() - p1.y()) >= 6.0
                elif isinstance(item, EmojiAnnotationItem):
                    # Both single-click stamp (64x64) and drag-to-size are valid
                    r = item.scene_rect()
                    keep = r.width() >= 12.0 and r.height() >= 12.0
                elif isinstance(item, (RectAnnotationItem, EllipseAnnotationItem, BlurAnnotationItem)):
                    r = item.scene_rect()
                    keep = r.width() >= 5.0 and r.height() >= 5.0
                    if isinstance(item, BlurAnnotationItem):
                        item.set_preview_outline(False)

                # Remove temporary preview; push clean AddItemCommand if valid
                if item.scene() is self:
                    self.removeItem(item)

                if keep:
                    desc_map = {
                        "rect": "Add Rectangle",
                        "ellipse": "Add Ellipse",
                        "arrow": "Add Arrow",
                        "line": "Add Line",
                        "emoji": "Add Emoji",
                        "blur": "Add Blur Box",
                    }
                    desc = desc_map.get(getattr(item, "annotation_kind", ""), "Add Annotation")
                    self.undo_stack.push(AddItemCommand(self, item, desc))
                    # Auto-select newly drawn symbol so its resize handles are immediately accessible
                    self.clearSelection()
                    item.setSelected(True)
                    self._emit_annotation_count()

            event.accept()
            return

        super().mouseReleaseEvent(event)


class AnnotationView(QGraphicsView):
    """
    Zoomable, pannable QGraphicsView for AnnotationScene with crisp rendering
    and ergonomic keyboard/cursor handling.
    """

    zoomChanged = pyqtSignal(float)

    def __init__(self, scene: AnnotationScene, parent: Any = None) -> None:
        super().__init__(scene, parent)
        self._scene = scene
        self._zoom = 1.0
        self._space_panning = False
        self._pan_active = False
        self._pan_start = QPoint()
        self._canvas_border_color = QColor("#334155")
        self._canvas_shadow_alpha = 100

        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QBrush(QColor("#0f172a")))
        self.setFrameShape(QGraphicsView.Shape.NoFrame)

        self._scene.toolChanged.connect(self._sync_cursor_and_drag_mode)
        self._sync_cursor_and_drag_mode(self._scene.tool)

    def set_theme(self, bg_hex: str, border_hex: str, shadow_alpha: int = 100) -> None:
        self._canvas_border_color = QColor(border_hex)
        self._canvas_shadow_alpha = max(0, min(255, int(shadow_alpha)))
        self.setBackgroundBrush(QBrush(QColor(bg_hex)))
        self.viewport().update()

    @property
    def zoom_factor(self) -> float:
        return self._zoom

    def _sync_cursor_and_drag_mode(self, tool: Tool) -> None:
        if self._space_panning:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            return

        if tool == Tool.SELECT:
            self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        elif tool == Tool.TEXT:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)

    # ---- Zoom controls ----

    def set_zoom(self, factor: float) -> None:
        clamped = max(0.15, min(6.0, float(factor)))
        self._zoom = clamped
        self.resetTransform()
        self.scale(self._zoom, self._zoom)
        # Recompute zoom-compensated handle geometry for all annotation items
        for item in self._scene.annotation_items():
            if hasattr(item, "prepareGeometryChange"):
                item.prepareGeometryChange()
            item.update()
        self.zoomChanged.emit(self._zoom)

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom * 1.2)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom / 1.2)

    def zoom_reset(self) -> None:
        self.set_zoom(1.0)

    def zoom_fit(self) -> None:
        if not self._scene.has_image():
            return
        rect = self._scene.sceneRect()
        if rect.isEmpty():
            return
        vw = max(1, self.viewport().width() - 48)
        vh = max(1, self.viewport().height() - 48)
        scale = min(vw / rect.width(), vh / rect.height(), 1.0)
        self.set_zoom(scale)
        self.centerOn(rect.center())

    # ---- Canvas backdrop with subtle border around screenshot ----

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        if not self._scene.has_image():
            return
        sr = self._scene.sceneRect()
        painter.save()
        # Subtle drop shadow behind the screenshot canvas
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, self._canvas_shadow_alpha))
        painter.drawRect(sr.translated(6, 6))
        # Crisp subtle outline framing the screenshot
        pen = QPen(self._canvas_border_color, 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sr)
        painter.restore()

    # ---- Events ----

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_in()
            elif delta < 0:
                self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton or (
            self._space_panning and event.button() == Qt.MouseButton.LeftButton
        ):
            self._pan_active = True
            self._pan_start = event.pos()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pan_active:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            hbar = self.horizontalScrollBar()
            vbar = self.verticalScrollBar()
            hbar.setValue(hbar.value() - delta.x())
            vbar.setValue(vbar.value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._pan_active:
            self._pan_active = False
            self._sync_cursor_and_drag_mode(self._scene.tool)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Don't hijack keys while user is typing inside an inline text annotation
        if self._scene.active_text_editor() is not None:
            super().keyPressEvent(event)
            return

        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._scene.delete_selected():
                event.accept()
                return

        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_panning = True
            self._sync_cursor_and_drag_mode(self._scene.tool)
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self._scene.clearSelection()
            self._scene.set_tool(Tool.SELECT)
            event.accept()
            return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_panning = False
            self._pan_active = False
            self._sync_cursor_and_drag_mode(self._scene.tool)
            event.accept()
            return
        super().keyReleaseEvent(event)
