"""
Object-based interactive annotation items for QGraphicsScene.

Every annotation (Rectangle, Ellipse, Arrow, Editable Text, Dynamic Blur/Pixelate)
is an independent QGraphicsItem with interactive selection, dragging, handle-based
resizing, property live-updating, and clean export rendering (no handles when deselected).
"""

from __future__ import annotations

import math
from typing import Any

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QPolygonF,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QGraphicsBlurEffect,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSceneHoverEvent,
    QGraphicsSceneMouseEvent,
    QGraphicsTextItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

HANDLE_SIZE = 11.0
HANDLE_HALF = HANDLE_SIZE / 2.0
MIN_BOX_SIZE = 8.0


def item_view_scale(item: QGraphicsItem) -> float:
    """Return the active QGraphicsView zoom factor so resize handles stay crisp at any zoom."""
    sc = item.scene()
    if sc is not None:
        views = sc.views()
        if views:
            scale = float(views[0].transform().m11())
            if scale > 0.05:
                return max(0.15, min(6.0, scale))
    return 1.0

HANDLE_CURSORS: dict[str, Qt.CursorShape] = {
    "tl": Qt.CursorShape.SizeFDiagCursor,
    "br": Qt.CursorShape.SizeFDiagCursor,
    "tr": Qt.CursorShape.SizeBDiagCursor,
    "bl": Qt.CursorShape.SizeBDiagCursor,
    "t": Qt.CursorShape.SizeVerCursor,
    "b": Qt.CursorShape.SizeVerCursor,
    "l": Qt.CursorShape.SizeHorCursor,
    "r": Qt.CursorShape.SizeHorCursor,
}


def compute_pixelated_patch(image: QImage, region: QRect, block_size: int) -> QImage:
    """Create a crisp mosaic/pixelated QImage from `region` of `image`."""
    clipped = region.intersected(image.rect())
    if clipped.isEmpty():
        return QImage()
    patch = image.copy(clipped)
    block = max(2, int(block_size))
    dw = max(1, int(round(clipped.width() / block)))
    dh = max(1, int(round(clipped.height() / block)))
    down = patch.scaled(
        dw,
        dh,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    return down.scaled(
        clipped.width(),
        clipped.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )


def compute_gaussian_blur_patch(image: QImage, region: QRect, radius: float) -> QImage:
    """
    Create a smooth Gaussian-blurred QImage from `region` of `image`.
    Samples a padded margin around `region` before blurring so borders never darken/bleed.
    """
    clipped = region.intersected(image.rect())
    if clipped.isEmpty():
        return QImage()

    r = max(1.0, float(radius))
    pad = int(math.ceil(r * 2.0))
    expanded = clipped.adjusted(-pad, -pad, pad, pad).intersected(image.rect())
    padded_patch = image.copy(expanded)

    tmp_scene = QGraphicsScene()
    pix_item = QGraphicsPixmapItem(QPixmap.fromImage(padded_patch))
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(r)
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    pix_item.setGraphicsEffect(effect)
    tmp_scene.addItem(pix_item)

    out = QImage(expanded.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    src_rect = QRectF(0.0, 0.0, float(expanded.width()), float(expanded.height()))
    tmp_scene.render(painter, src_rect, src_rect)
    painter.end()

    # Extract only the exact target region inside the padded result
    inner = QRect(
        clipped.x() - expanded.x(),
        clipped.y() - expanded.y(),
        clipped.width(),
        clipped.height(),
    )
    return out.copy(inner)


class AnnotationMixin:
    """Common interface for all annotation items."""

    annotation_kind: str = "generic"

    def get_annotation_property(self, name: str) -> Any:
        return None

    def set_annotation_property(self, name: str, value: Any) -> None:
        pass

    def on_added_to_scene(self) -> None:
        pass


class ResizableBoxItem(QGraphicsItem, AnnotationMixin):
    """
    Base class for rectangular-bounds annotations (Rectangle, Ellipse, Blur).

    Maintains `_rect` in local coordinates with topLeft=(0, 0) and uses `pos()`
    for scene placement. Provides 8 interactive resize handles when selected.
    """

    def __init__(
        self,
        scene_rect: QRectF,
        color: QColor | None = None,
        stroke_width: int = 3,
    ) -> None:
        super().__init__()
        norm = scene_rect.normalized()
        self._rect = QRectF(0.0, 0.0, max(1.0, norm.width()), max(1.0, norm.height()))
        self._color = QColor(color) if color is not None else QColor("#ef4444")
        self._stroke_width = max(1, int(stroke_width))

        self._active_handle: str | None = None
        self._resize_anchor_rect: QRectF | None = None
        self._resize_old_state: QRectF | None = None
        self._press_positions: dict[QGraphicsItem, QPointF] = {}

        self.setPos(norm.topLeft())
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)

    # ---- Geometry state helpers ----

    def scene_rect(self) -> QRectF:
        return QRectF(self.pos(), self._rect.size())

    def set_scene_rect(self, rect: QRectF) -> None:
        norm = rect.normalized()
        w = max(1.0, norm.width())
        h = max(1.0, norm.height())
        self.prepareGeometryChange()
        self._rect = QRectF(0.0, 0.0, w, h)
        self.setPos(norm.topLeft())
        self._on_geometry_updated()
        self.update()

    def get_geometry_state(self) -> QRectF:
        return QRectF(self.scene_rect())

    def set_geometry_state(self, state: QRectF) -> None:
        self.set_scene_rect(state)

    def _on_geometry_updated(self) -> None:
        """Hook for subclasses (e.g., BlurAnnotationItem) when size/position changes."""
        pass

    # ---- Property interface ----

    def get_annotation_property(self, name: str) -> Any:
        if name == "color":
            return QColor(self._color)
        if name == "stroke_width":
            return self._stroke_width
        return None

    def set_annotation_property(self, name: str, value: Any) -> None:
        if name == "color":
            self._color = QColor(value)
            self.update()
        elif name == "stroke_width":
            self.prepareGeometryChange()
            self._stroke_width = max(1, int(value))
            self.update()

    # ---- Resize handles (zoom-compensated so handles stay crisp & easy to grab) ----

    def _handle_size_scene(self) -> float:
        return HANDLE_SIZE / item_view_scale(self)

    def _handle_hit_pad(self) -> float:
        return 7.0 / item_view_scale(self)

    def _handle_rects(self) -> dict[str, QRectF]:
        r = self._rect
        cx = r.center().x()
        cy = r.center().y()
        hs = self._handle_size_scene()
        hh = hs / 2.0
        return {
            "tl": QRectF(r.left() - hh, r.top() - hh, hs, hs),
            "t": QRectF(cx - hh, r.top() - hh, hs, hs),
            "tr": QRectF(r.right() - hh, r.top() - hh, hs, hs),
            "r": QRectF(r.right() - hh, cy - hh, hs, hs),
            "br": QRectF(r.right() - hh, r.bottom() - hh, hs, hs),
            "b": QRectF(cx - hh, r.bottom() - hh, hs, hs),
            "bl": QRectF(r.left() - hh, r.bottom() - hh, hs, hs),
            "l": QRectF(r.left() - hh, cy - hh, hs, hs),
        }

    def _handle_at(self, local_pos: QPointF) -> str | None:
        if not self.isSelected():
            return None
        pad = self._handle_hit_pad()
        for name, rect in self._handle_rects().items():
            if rect.adjusted(-pad, -pad, pad, pad).contains(local_pos):
                return name
        return None

    def has_handle_at_scene_pos(self, scene_pos: QPointF) -> bool:
        return self._handle_at(self.mapFromScene(scene_pos)) is not None

    def boundingRect(self) -> QRectF:
        margin = max(self._stroke_width / 2.0, self._handle_size_scene() / 2.0 + self._handle_hit_pad()) + 6.0
        return self._rect.adjusted(-margin, -margin, margin, margin)

    def _draw_selection_chrome(self, painter: QPainter) -> None:
        if not self.isSelected():
            return
        painter.save()
        dash_pen = QPen(QColor("#38bdf8"), 1.25, Qt.PenStyle.DashLine)
        dash_pen.setCosmetic(True)
        painter.setPen(dash_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._rect)

        handle_pen = QPen(QColor("#0284c7"), 1.5)
        handle_pen.setCosmetic(True)
        painter.setPen(handle_pen)
        painter.setBrush(QBrush(QColor("#ffffff")))
        for rect in self._handle_rects().values():
            painter.drawRect(rect)
        painter.restore()

    # ---- Hover & mouse interaction ----

    def hoverMoveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        handle = self._handle_at(event.pos())
        if handle is not None:
            self.setCursor(QCursor(HANDLE_CURSORS[handle]))
        elif self.isSelected():
            self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        else:
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        self.unsetCursor()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._handle_at(event.pos())
            if handle is not None:
                self._active_handle = handle
                self._resize_anchor_rect = self.scene_rect()
                self._resize_old_state = self.get_geometry_state()
                event.accept()
                return

            # Record starting positions of all selected items (or self) for move undo
            sc = self.scene()
            self._press_positions = {}
            if sc is not None:
                targets = list(sc.selectedItems()) if self.isSelected() else [self]
                if self not in targets:
                    targets.append(self)
                for item in targets:
                    self._press_positions[item] = QPointF(item.pos())

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._active_handle is not None and self._resize_anchor_rect is not None:
            sp = event.scenePos()
            r = QRectF(self._resize_anchor_rect)
            left, top, right, bottom = r.left(), r.top(), r.right(), r.bottom()

            h = self._active_handle
            if "l" in h:
                left = sp.x()
            if "r" in h:
                right = sp.x()
            if "t" in h:
                top = sp.y()
            if "b" in h:
                bottom = sp.y()

            new_rect = QRectF(QPointF(left, top), QPointF(right, bottom)).normalized()
            if new_rect.width() < MIN_BOX_SIZE:
                if "l" in h and "r" not in h:
                    new_rect.setLeft(new_rect.right() - MIN_BOX_SIZE)
                else:
                    new_rect.setWidth(MIN_BOX_SIZE)
            if new_rect.height() < MIN_BOX_SIZE:
                if "t" in h and "b" not in h:
                    new_rect.setTop(new_rect.bottom() - MIN_BOX_SIZE)
                else:
                    new_rect.setHeight(MIN_BOX_SIZE)

            self.set_scene_rect(new_rect)
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._active_handle is not None:
            old_state = self._resize_old_state
            new_state = self.get_geometry_state()
            self._active_handle = None
            self._resize_anchor_rect = None
            self._resize_old_state = None
            sc = self.scene()
            if sc is not None and old_state is not None and old_state != new_state:
                if hasattr(sc, "record_geometry_change"):
                    sc.record_geometry_change(self, old_state, new_state)
            event.accept()
            return

        super().mouseReleaseEvent(event)

        if self._press_positions:
            moves = []
            for item, old_pos in self._press_positions.items():
                if item.pos() != old_pos:
                    moves.append((item, old_pos, QPointF(item.pos())))
            self._press_positions.clear()
            sc = self.scene()
            if moves and sc is not None and hasattr(sc, "record_moves"):
                sc.record_moves(moves)


class RectAnnotationItem(ResizableBoxItem):
    """Transparent-fill rectangle annotation."""

    annotation_kind = "rect"

    def shape(self) -> QPainterPath:
        outline = QPainterPath()
        outline.addRect(self._rect)
        stroker = QPainterPathStroker()
        stroker.setWidth(max(18.0 / item_view_scale(self), float(self._stroke_width) + 12.0))
        hit = stroker.createStroke(outline)
        if self.isSelected():
            pad = self._handle_hit_pad()
            for hrect in self._handle_rects().values():
                hit.addRect(hrect.adjusted(-pad, -pad, pad, pad))
        return hit

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(
            self._color,
            float(self._stroke_width),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.SquareCap,
            Qt.PenJoinStyle.MiterJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._rect)
        painter.restore()
        self._draw_selection_chrome(painter)


class EllipseAnnotationItem(ResizableBoxItem):
    """Transparent-fill circle / ellipse annotation."""

    annotation_kind = "ellipse"

    def shape(self) -> QPainterPath:
        outline = QPainterPath()
        outline.addEllipse(self._rect)
        stroker = QPainterPathStroker()
        stroker.setWidth(max(18.0 / item_view_scale(self), float(self._stroke_width) + 12.0))
        hit = stroker.createStroke(outline)
        if self.isSelected():
            pad = self._handle_hit_pad()
            for hrect in self._handle_rects().values():
                hit.addRect(hrect.adjusted(-pad, -pad, pad, pad))
        return hit

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(self._color, float(self._stroke_width))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(self._rect)
        painter.restore()
        self._draw_selection_chrome(painter)


class BlurAnnotationItem(ResizableBoxItem):
    """
    Privacy blur / pixelate box.

    Dynamically recalculates pixelation (mosaic) or Gaussian blur from the
    underlying base screenshot coordinates whenever created, moved, resized,
    or when blur intensity/mode changes.
    """

    annotation_kind = "blur"

    def __init__(
        self,
        scene_rect: QRectF,
        blur_intensity: int = 12,
        blur_mode: str = "pixelate",
    ) -> None:
        self._blur_intensity = max(2, int(blur_intensity))
        self._blur_mode = blur_mode if blur_mode in ("pixelate", "gaussian") else "pixelate"
        self._cached_pixmap = QPixmap()
        self._cached_local_rect = QRectF()
        self._preview_outline = False
        super().__init__(scene_rect, color=QColor("#38bdf8"), stroke_width=1)

    def set_preview_outline(self, active: bool) -> None:
        self._preview_outline = active
        self.update()

    def on_added_to_scene(self) -> None:
        self.recalculate_blur()

    def get_annotation_property(self, name: str) -> Any:
        if name == "blur_intensity":
            return self._blur_intensity
        if name == "blur_mode":
            return self._blur_mode
        return None

    def set_annotation_property(self, name: str, value: Any) -> None:
        if name == "blur_intensity":
            self._blur_intensity = max(2, min(40, int(value)))
            self.recalculate_blur()
        elif name == "blur_mode":
            if value in ("pixelate", "gaussian"):
                self._blur_mode = value
                self.recalculate_blur()

    def _on_geometry_updated(self) -> None:
        self.recalculate_blur()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        result = super().itemChange(change, value)
        if change in (
            QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemSceneHasChanged,
        ):
            self.recalculate_blur()
        return result

    def recalculate_blur(self) -> None:
        """Sample the underlying base screenshot at current scene coordinates and rebuild blur."""
        sc = self.scene()
        if sc is None or not hasattr(sc, "base_image"):
            return
        base_image: QImage = sc.base_image
        if base_image is None or base_image.isNull():
            self._cached_pixmap = QPixmap()
            self._cached_local_rect = QRectF()
            self.update()
            return

        sr = self.scene_rect()
        int_rect = QRect(
            int(math.floor(sr.left())),
            int(math.floor(sr.top())),
            max(1, int(math.ceil(sr.right())) - int(math.floor(sr.left()))),
            max(1, int(math.ceil(sr.bottom())) - int(math.floor(sr.top()))),
        )
        clipped = int_rect.intersected(base_image.rect())
        if clipped.isEmpty():
            self._cached_pixmap = QPixmap()
            self._cached_local_rect = QRectF()
            self.update()
            return

        if self._blur_mode == "gaussian":
            processed = compute_gaussian_blur_patch(base_image, clipped, float(self._blur_intensity))
        else:
            processed = compute_pixelated_patch(base_image, clipped, self._blur_intensity)

        self._cached_pixmap = QPixmap.fromImage(processed)
        # Map the clipped scene region back to local coordinates of this item
        local_top_left = QPointF(clipped.left() - sr.left(), clipped.top() - sr.top())
        self._cached_local_rect = QRectF(
            local_top_left.x(),
            local_top_left.y(),
            float(clipped.width()),
            float(clipped.height()),
        )
        self.update()

    def shape(self) -> QPainterPath:
        hit = QPainterPath()
        hit.addRect(self._rect)
        if self.isSelected():
            pad = self._handle_hit_pad()
            for hrect in self._handle_rects().values():
                hit.addRect(hrect.adjusted(-pad, -pad, pad, pad))
        return hit

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setClipRect(self._rect)
        if not self._cached_pixmap.isNull():
            painter.drawPixmap(self._cached_local_rect, self._cached_pixmap, QRectF(self._cached_pixmap.rect()))
        else:
            # Subtle placeholder only if dragged entirely outside base image
            painter.fillRect(self._rect, QColor(148, 163, 184, 70))
        painter.restore()

        if self._preview_outline and not self.isSelected():
            painter.save()
            pen = QPen(QColor("#38bdf8"), 1.5, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect)
            painter.restore()

        self._draw_selection_chrome(painter)


class EmojiAnnotationItem(ResizableBoxItem):
    """
    Full-color scalable Emoji sticker annotation.

    Supports click-to-stamp or drag-to-size, dragging to reposition,
    8-handle interactive resizing, undo/redo, and clean handle-free PNG export.
    """

    annotation_kind = "emoji"

    def __init__(self, scene_rect: QRectF, emoji: str = "🔥") -> None:
        self._emoji = emoji or "🔥"
        super().__init__(scene_rect, color=QColor("#ffffff"), stroke_width=1)

    @property
    def emoji(self) -> str:
        return self._emoji

    def get_annotation_property(self, name: str) -> Any:
        if name == "emoji":
            return self._emoji
        if name == "font_size":
            return max(10, min(96, int(round(min(self._rect.width(), self._rect.height()) * 0.72))))
        return None

    def set_annotation_property(self, name: str, value: Any) -> None:
        if name == "emoji":
            val = str(value).strip()
            if val:
                self._emoji = val
                self.update()
        elif name == "font_size":
            side = max(24.0, float(int(value)) / 0.72)
            center = self.scene_rect().center()
            new_rect = QRectF(center.x() - side / 2.0, center.y() - side / 2.0, side, side)
            self.set_scene_rect(new_rect)

    def shape(self) -> QPainterPath:
        hit = QPainterPath()
        hit.addRect(self._rect)
        if self.isSelected():
            pad = self._handle_hit_pad()
            for hrect in self._handle_rects().values():
                hit.addRect(hrect.adjusted(-pad, -pad, pad, pad))
        return hit

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        side = min(self._rect.width(), self._rect.height())
        px_size = max(10, int(round(side * 0.74)))
        font = QFont("Segoe UI Emoji")
        font.setPixelSize(px_size)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(self._rect, Qt.AlignmentFlag.AlignCenter, self._emoji)
        painter.restore()
        self._draw_selection_chrome(painter)


class ArrowAnnotationItem(QGraphicsItem, AnnotationMixin):
    """
    Directional arrow annotation with smooth shaft, proportional arrowhead,
    draggable body, and 2 interactive endpoint handles (tail & head).
    """

    annotation_kind = "arrow"

    def __init__(
        self,
        p1: QPointF,
        p2: QPointF,
        color: QColor | None = None,
        stroke_width: int = 4,
    ) -> None:
        super().__init__()
        self._color = QColor(color) if color is not None else QColor("#ef4444")
        self._stroke_width = max(1, int(stroke_width))
        self._p1 = QPointF(0.0, 0.0)
        self._p2 = QPointF(p2.x() - p1.x(), p2.y() - p1.y())
        self.setPos(p1)

        self._active_handle: str | None = None
        self._resize_old_state: tuple[QPointF, QPointF] | None = None
        self._press_positions: dict[QGraphicsItem, QPointF] = {}

        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)

    # ---- Geometry state (stored as scene endpoints for clean undo/redo) ----

    def scene_endpoints(self) -> tuple[QPointF, QPointF]:
        return self.mapToScene(self._p1), self.mapToScene(self._p2)

    def set_scene_endpoints(self, sp1: QPointF, sp2: QPointF) -> None:
        self.prepareGeometryChange()
        self.setPos(sp1)
        self._p1 = QPointF(0.0, 0.0)
        self._p2 = QPointF(sp2.x() - sp1.x(), sp2.y() - sp1.y())
        self.update()

    def get_geometry_state(self) -> tuple[QPointF, QPointF]:
        a, b = self.scene_endpoints()
        return (QPointF(a), QPointF(b))

    def set_geometry_state(self, state: tuple[QPointF, QPointF]) -> None:
        self.set_scene_endpoints(state[0], state[1])

    def get_annotation_property(self, name: str) -> Any:
        if name == "color":
            return QColor(self._color)
        if name == "stroke_width":
            return self._stroke_width
        return None

    def set_annotation_property(self, name: str, value: Any) -> None:
        if name == "color":
            self._color = QColor(value)
            self.update()
        elif name == "stroke_width":
            self.prepareGeometryChange()
            self._stroke_width = max(1, int(value))
            self.update()

    def _head_metrics(self) -> tuple[float, float, QPolygonF, QPointF]:
        dx = self._p2.x() - self._p1.x()
        dy = self._p2.y() - self._p1.y()
        length = math.hypot(dx, dy)
        if length < 1e-3:
            return 0.0, 0.0, QPolygonF(), QPointF(self._p1)

        head_len = min(max(14.0, self._stroke_width * 4.2), length * 0.55)
        head_width = min(max(11.0, self._stroke_width * 3.1), head_len * 0.9)
        angle = math.atan2(dy, dx)

        ux = math.cos(angle)
        uy = math.sin(angle)
        px = -uy
        py = ux

        base_center = QPointF(self._p2.x() - ux * head_len, self._p2.y() - uy * head_len)
        left_wing = QPointF(
            base_center.x() + px * (head_width / 2.0),
            base_center.y() + py * (head_width / 2.0),
        )
        right_wing = QPointF(
            base_center.x() - px * (head_width / 2.0),
            base_center.y() - py * (head_width / 2.0),
        )
        # Slightly overlap shaft into head so there is never an anti-aliasing seam
        shaft_end = QPointF(
            self._p2.x() - ux * (head_len * 0.72),
            self._p2.y() - uy * (head_len * 0.72),
        )
        poly = QPolygonF([self._p2, left_wing, right_wing])
        return head_len, head_width, poly, shaft_end

    def _handle_size_scene(self) -> float:
        return (HANDLE_SIZE + 1.0) / item_view_scale(self)

    def _handle_hit_pad(self) -> float:
        return 8.0 / item_view_scale(self)

    def _handle_rects(self) -> dict[str, QRectF]:
        hs = self._handle_size_scene()
        hh = hs / 2.0
        return {
            "p1": QRectF(self._p1.x() - hh, self._p1.y() - hh, hs, hs),
            "p2": QRectF(self._p2.x() - hh, self._p2.y() - hh, hs, hs),
        }

    def _handle_at(self, local_pos: QPointF) -> str | None:
        if not self.isSelected():
            return None
        pad = self._handle_hit_pad()
        for name, rect in self._handle_rects().items():
            if rect.adjusted(-pad, -pad, pad, pad).contains(local_pos):
                return name
        return None

    def has_handle_at_scene_pos(self, scene_pos: QPointF) -> bool:
        return self._handle_at(self.mapFromScene(scene_pos)) is not None

    def boundingRect(self) -> QRectF:
        extra = max(24.0, self._stroke_width * 4.5, self._handle_size_scene() + self._handle_hit_pad()) + 6.0
        rect = QRectF(self._p1, self._p2).normalized()
        return rect.adjusted(-extra, -extra, extra, extra)

    def shape(self) -> QPainterPath:
        line_path = QPainterPath()
        line_path.moveTo(self._p1)
        line_path.lineTo(self._p2)

        stroker = QPainterPathStroker()
        stroker.setWidth(max(18.0 / item_view_scale(self), float(self._stroke_width) + 12.0))
        hit = stroker.createStroke(line_path)

        _, _, poly, _ = self._head_metrics()
        if not poly.isEmpty():
            hit.addPolygon(poly)

        if self.isSelected():
            pad = self._handle_hit_pad()
            for hrect in self._handle_rects().values():
                hit.addRect(hrect.adjusted(-pad, -pad, pad, pad))
        return hit

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        _, _, poly, shaft_end = self._head_metrics()

        pen = QPen(
            self._color,
            float(self._stroke_width),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.drawLine(self._p1, shaft_end)

        if not poly.isEmpty():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(self._color))
            painter.drawPolygon(poly)

        # Endpoint handles ONLY when selected
        if self.isSelected():
            handle_pen = QPen(QColor("#0284c7"), 1.6)
            handle_pen.setCosmetic(True)
            painter.setPen(handle_pen)
            painter.setBrush(QBrush(QColor("#ffffff")))
            for hrect in self._handle_rects().values():
                painter.drawEllipse(hrect)

        painter.restore()

    def hoverMoveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        if self._handle_at(event.pos()) is not None:
            self.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        elif self.isSelected():
            self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        else:
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        self.unsetCursor()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._handle_at(event.pos())
            if handle is not None:
                self._active_handle = handle
                self._resize_old_state = self.get_geometry_state()
                event.accept()
                return

            sc = self.scene()
            self._press_positions = {}
            if sc is not None:
                targets = list(sc.selectedItems()) if self.isSelected() else [self]
                if self not in targets:
                    targets.append(self)
                for item in targets:
                    self._press_positions[item] = QPointF(item.pos())

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._active_handle is not None:
            sp1, sp2 = self.scene_endpoints()
            sp = event.scenePos()
            if self._active_handle == "p1":
                self.set_scene_endpoints(sp, sp2)
            else:
                self.set_scene_endpoints(sp1, sp)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._active_handle is not None:
            old_state = self._resize_old_state
            new_state = self.get_geometry_state()
            self._active_handle = None
            self._resize_old_state = None
            sc = self.scene()
            if sc is not None and old_state is not None and old_state != new_state:
                if hasattr(sc, "record_geometry_change"):
                    sc.record_geometry_change(self, old_state, new_state)
            event.accept()
            return

        super().mouseReleaseEvent(event)

        if self._press_positions:
            moves = []
            for item, old_pos in self._press_positions.items():
                if item.pos() != old_pos:
                    moves.append((item, old_pos, QPointF(item.pos())))
            self._press_positions.clear()
            sc = self.scene()
            if moves and sc is not None and hasattr(sc, "record_moves"):
                sc.record_moves(moves)


class LineAnnotationItem(ArrowAnnotationItem):
    """
    Plain straight-line annotation (no arrowhead) with draggable body
    and 2 interactive endpoint handles (p1 & p2) when selected.
    """

    annotation_kind = "line"

    def shape(self) -> QPainterPath:
        line_path = QPainterPath()
        line_path.moveTo(self._p1)
        line_path.lineTo(self._p2)

        stroker = QPainterPathStroker()
        stroker.setWidth(max(18.0 / item_view_scale(self), float(self._stroke_width) + 12.0))
        hit = stroker.createStroke(line_path)

        if self.isSelected():
            pad = self._handle_hit_pad()
            for hrect in self._handle_rects().values():
                hit.addRect(hrect.adjusted(-pad, -pad, pad, pad))
        return hit

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pen = QPen(
            self._color,
            float(self._stroke_width),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.drawLine(self._p1, self._p2)

        # Endpoint handles ONLY when selected
        if self.isSelected():
            handle_pen = QPen(QColor("#0284c7"), 1.6)
            handle_pen.setCosmetic(True)
            painter.setPen(handle_pen)
            painter.setBrush(QBrush(QColor("#ffffff")))
            for hrect in self._handle_rects().values():
                painter.drawEllipse(hrect)

        painter.restore()


class TextAnnotationItem(QGraphicsTextItem, AnnotationMixin):
    """
    Editable inline text annotation.

    - Click to place and immediately type inline.
    - Double-click existing text to re-enter inline editing.
    - Drag to reposition when not actively editing.
    - Esc or clicking outside finishes editing and pushes undo command.
    """

    annotation_kind = "text"

    def __init__(
        self,
        pos: QPointF,
        color: QColor | None = None,
        font_size: int = 22,
        text: str = "",
        is_new: bool = False,
    ) -> None:
        super().__init__(text)
        self._color = QColor(color) if color is not None else QColor("#ef4444")
        self._font_size = max(10, int(font_size))
        self._is_new = is_new
        self._editing = False
        self._text_before_edit = text
        self._press_positions: dict[QGraphicsItem, QPointF] = {}
        self._resizing_font = False
        self._resize_start_y = 0.0
        self._resize_start_size = self._font_size

        self.setPos(pos)
        self._apply_font()
        self.setDefaultTextColor(self._color)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsFocusable
        )
        self.setAcceptHoverEvents(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

    def _resize_handle_rect(self) -> QRectF:
        hs = HANDLE_SIZE / item_view_scale(self)
        br = super().boundingRect().bottomRight()
        return QRectF(br.x() - hs * 0.6, br.y() - hs * 0.6, hs, hs)

    def _is_on_resize_handle(self, local_pos: QPointF) -> bool:
        if not self.isSelected() or self._editing:
            return False
        pad = 7.0 / item_view_scale(self)
        return self._resize_handle_rect().adjusted(-pad, -pad, pad, pad).contains(local_pos)

    def has_handle_at_scene_pos(self, scene_pos: QPointF) -> bool:
        return self._is_on_resize_handle(self.mapFromScene(scene_pos))

    def hoverMoveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        if self._is_on_resize_handle(event.pos()):
            self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
        elif self.isSelected() and not self._editing:
            self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        else:
            self.unsetCursor()
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event: QGraphicsSceneHoverEvent) -> None:
        self.unsetCursor()
        super().hoverLeaveEvent(event)

    def _apply_font(self) -> None:
        font = QFont("Segoe UI", self._font_size, QFont.Weight.Bold)
        self.setFont(font)

    @property
    def is_editing(self) -> bool:
        return self._editing

    def get_annotation_property(self, name: str) -> Any:
        if name == "color":
            return QColor(self._color)
        if name == "font_size":
            return self._font_size
        return None

    def set_annotation_property(self, name: str, value: Any) -> None:
        if name == "color":
            self._color = QColor(value)
            self.setDefaultTextColor(self._color)
            self.update()
        elif name == "font_size":
            self._font_size = max(10, min(96, int(value)))
            self._apply_font()
            self.update()

    def begin_editing(self) -> None:
        """Enter inline text editing mode and place cursor at end."""
        self._editing = True
        self._text_before_edit = self.toPlainText()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)
        self.update()

    def finish_editing(self) -> None:
        """Commit text edit and exit inline editing mode."""
        if not self._editing:
            return
        self._editing = False
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.clearFocus()

        current_text = self.toPlainText()
        sc = self.scene()

        if not current_text.strip():
            # Empty newly created text -> silently discard; emptied existing text -> delete via undo
            if self._is_new:
                if sc is not None:
                    sc.removeItem(self)
            else:
                if sc is not None and hasattr(sc, "delete_items"):
                    sc.delete_items([self])
            return

        if self._is_new:
            self._is_new = False
            if sc is not None and hasattr(sc, "commit_new_text_item"):
                sc.commit_new_text_item(self)
        elif current_text != self._text_before_edit:
            if sc is not None and hasattr(sc, "record_text_edit"):
                sc.record_text_edit(self, self._text_before_edit, current_text)

        self.update()

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self._editing:
            self.begin_editing()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self._editing and event.button() == Qt.MouseButton.LeftButton:
            if self._is_on_resize_handle(event.pos()):
                self._resizing_font = True
                self._resize_start_y = event.scenePos().y()
                self._resize_start_size = self._font_size
                event.accept()
                return

            sc = self.scene()
            self._press_positions = {}
            if sc is not None:
                targets = list(sc.selectedItems()) if self.isSelected() else [self]
                if self not in targets:
                    targets.append(self)
                for item in targets:
                    self._press_positions[item] = QPointF(item.pos())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._resizing_font:
            dy = event.scenePos().y() - self._resize_start_y
            new_size = max(10, min(120, int(round(self._resize_start_size + dy * 0.45))))
            if new_size != self._font_size:
                self.set_annotation_property("font_size", new_size)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._resizing_font:
            self._resizing_font = False
            old_size = self._resize_start_size
            new_size = self._font_size
            sc = self.scene()
            if sc is not None and old_size != new_size and hasattr(sc, "record_property_change"):
                sc.record_property_change(self, "font_size", old_size, new_size, "Resize Text")
            event.accept()
            return

        super().mouseReleaseEvent(event)
        if not self._editing and self._press_positions:
            moves = []
            for item, old_pos in self._press_positions.items():
                if item.pos() != old_pos:
                    moves.append((item, old_pos, QPointF(item.pos())))
            self._press_positions.clear()
            sc = self.scene()
            if moves and sc is not None and hasattr(sc, "record_moves"):
                sc.record_moves(moves)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._editing and event.key() == Qt.Key.Key_Escape:
            self.finish_editing()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: Any) -> None:
        super().focusOutEvent(event)
        if self._editing:
            self.finish_editing()

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        # Suppress Qt's ugly default black dotted focus box; draw our own crisp chrome
        clean_opt = QStyleOptionGraphicsItem(option)
        clean_opt.state &= ~clean_opt.state.State_Selected
        clean_opt.state &= ~clean_opt.state.State_HasFocus

        if self._editing or self.isSelected():
            painter.save()
            rect = self.boundingRect().adjusted(1, 1, -1, -1)
            pen_color = QColor("#22c55e") if self._editing else QColor("#38bdf8")
            pen = QPen(pen_color, 1.4, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(QColor(15, 23, 42, 45) if self._editing else Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 4, 4)

            if self.isSelected() and not self._editing:
                handle_pen = QPen(QColor("#0284c7"), 1.5)
                handle_pen.setCosmetic(True)
                painter.setPen(handle_pen)
                painter.setBrush(QBrush(QColor("#ffffff")))
                painter.drawRect(self._resize_handle_rect())
            painter.restore()

        super().paint(painter, clean_opt, widget)
