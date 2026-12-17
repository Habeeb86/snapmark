"""
Crisp programmatic vector icons rendered with QPainter so the app has zero
external icon asset dependencies and scales sharply on HiDPI displays.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def _make_icon(draw_fn, color: str = "#e2e8f0", size: int = 24) -> QIcon:
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_fn(painter, QColor(color), float(size))
    painter.end()
    return QIcon(pix)


def icon_select(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        poly = QPolygonF(
            [
                QPointF(6.0, 4.0),
                QPointF(6.0, 19.0),
                QPointF(10.2, 15.0),
                QPointF(13.2, 20.5),
                QPointF(15.6, 19.3),
                QPointF(12.6, 13.8),
                QPointF(18.0, 13.8),
            ]
        )
        p.setPen(QPen(c, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QBrush(c))
        p.drawPolygon(poly)

    return _make_icon(draw, color)


def icon_rect(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(4.0, 6.0, 16.0, 12.0), 2.0, 2.0)

    return _make_icon(draw, color)


def icon_ellipse(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(QPen(c, 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(4.0, 5.5, 16.0, 13.0))

    return _make_icon(draw, color)


def icon_arrow(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(QPen(c, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(5.0, 19.0), QPointF(18.0, 6.0))
        head = QPolygonF([QPointF(19.0, 5.0), QPointF(11.5, 6.2), QPointF(17.8, 12.5)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(c))
        p.drawPolygon(head)

    return _make_icon(draw, color)


def icon_line(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(QPen(c, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(5.0, 19.0), QPointF(19.0, 5.0))

    return _make_icon(draw, color)


def icon_emoji(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(QPen(c, 1.9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(4.0, 4.0, 16.0, 16.0))
        # Eyes
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(c))
        p.drawEllipse(QPointF(9.2, 10.2), 1.3, 1.3)
        p.drawEllipse(QPointF(14.8, 10.2), 1.3, 1.3)
        # Smile arc
        p.setPen(QPen(c, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(7.8, 10.5, 8.4, 6.2), 205 * 16, 130 * 16)

    return _make_icon(draw, color)


def icon_text(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(c)
        font = QFont("Segoe UI", 14, QFont.Weight.Bold)
        p.setFont(font)
        p.drawText(QRectF(0, 0, s, s), Qt.AlignmentFlag.AlignCenter, "T")

    return _make_icon(draw, color)


def icon_blur(color: str = "#e2e8f0") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        cell = 4.5
        start = 5.25
        for r in range(3):
            for col in range(3):
                alpha = 235 if (r + col) % 2 == 0 else 110
                fill = QColor(c)
                fill.setAlpha(alpha)
                p.setBrush(fill)
                p.drawRect(QRectF(start + col * cell, start + r * cell, cell - 0.5, cell - 0.5))

    return _make_icon(draw, color)


def icon_crop(color: str = "#ffffff") -> QIcon:
    def draw(p: QPainter, c: QColor, s: float) -> None:
        pen = QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # Dashed crop frame
        p.drawLine(QPointF(7.0, 3.5), QPointF(7.0, 17.0))
        p.drawLine(QPointF(7.0, 17.0), QPointF(20.5, 17.0))
        p.drawLine(QPointF(3.5, 7.0), QPointF(17.0, 7.0))
        p.drawLine(QPointF(17.0, 7.0), QPointF(17.0, 20.5))

    return _make_icon(draw, color)
