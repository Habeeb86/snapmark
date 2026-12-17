"""
Screen capture utilities and interactive region-cropping overlay.

Supports multi-monitor setups and HiDPI displays on Windows/macOS/Linux
using Qt's native OS-level screen grabbing.
"""

from __future__ import annotations

import os
import sys

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QWidget


def bring_window_to_front_win32(widget: QWidget, topmost: bool = False) -> None:
    """
    Reliably raise and activate a Qt window on Windows even when triggered
    from a background Global Hotkey (handles Windows foreground lock).
    """
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_SHOWWINDOW = 0x0040
        HWND_TOPMOST = -1
        HWND_NOTOPMOST = -2

        if topmost:
            user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            )
        else:
            user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            )
            user32.SetWindowPos(
                hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            )

        fg_hwnd = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(fg_tid, cur_tid, False)
    except Exception:
        pass


def grab_virtual_desktop() -> tuple[QPixmap, QRect, float]:
    """
    Capture the entire virtual desktop across all connected screens.

    Returns:
        (composite_pixmap, virtual_logical_rect, dpr)
        where composite_pixmap has devicePixelRatio == dpr and maps 1:1
        in logical coordinates to virtual_logical_rect.
    """
    screens = QGuiApplication.screens()
    if not screens:
        return QPixmap(), QRect(), 1.0

    virtual_rect = QRect()
    max_dpr = 1.0
    for screen in screens:
        virtual_rect = virtual_rect.united(screen.geometry())
        max_dpr = max(max_dpr, float(screen.devicePixelRatio()))

    phys_w = max(1, int(round(virtual_rect.width() * max_dpr)))
    phys_h = max(1, int(round(virtual_rect.height() * max_dpr)))

    composite = QPixmap(phys_w, phys_h)
    composite.setDevicePixelRatio(max_dpr)
    composite.fill(QColor(0, 0, 0))

    painter = QPainter(composite)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    for screen in screens:
        grabbed = screen.grabWindow(0)
        if grabbed.isNull():
            continue
        geo = screen.geometry()
        target = QRectF(
            float(geo.x() - virtual_rect.x()),
            float(geo.y() - virtual_rect.y()),
            float(geo.width()),
            float(geo.height()),
        )
        source = QRectF(0.0, 0.0, float(grabbed.width()), float(grabbed.height()))
        painter.drawPixmap(target, grabbed, source)
    painter.end()

    return composite, virtual_rect, max_dpr


def grab_primary_screen_normalized() -> QPixmap:
    """
    Grab the primary screen and return a crisp QPixmap with DPR normalized to 1.0
    so 1 canvas scene unit equals 1 physical pixel.
    """
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return QPixmap()
    pix = screen.grabWindow(0)
    if not pix.isNull():
        pix.setDevicePixelRatio(1.0)
    return pix


class CropOverlay(QWidget):
    """
    Frameless always-on-top fullscreen overlay showing a frozen desktop snapshot.
    Users click and drag to crop a region with live pixel-dimension feedback.
    """

    regionCaptured = pyqtSignal(QPixmap)
    captureCancelled = pyqtSignal()

    MIN_SELECTION_PX = 5

    def __init__(
        self,
        desktop_pixmap: QPixmap,
        virtual_rect: QRect,
        dpr: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._desktop_pixmap = desktop_pixmap
        self._virtual_rect = virtual_rect
        self._dpr = max(1.0, float(dpr))

        self._dragging = False
        self._finished = False
        self._origin = QPoint()
        self._current = QPoint()
        self._cursor_pos = QPoint(-1, -1)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(virtual_rect)

    def show_overlay(self) -> None:
        """Display the overlay covering the full virtual desktop with reliable foreground focus."""
        self.setGeometry(self._virtual_rect)
        self.show()
        # Re-apply exact virtual geometry after show() so multi-monitor bounds aren't clamped
        self.setGeometry(self._virtual_rect)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        bring_window_to_front_win32(self, topmost=True)

    def _selection_rect_logical(self) -> QRect:
        if not self._dragging:
            return QRect()
        return QRect(self._origin, self._current).normalized().intersected(self.rect())

    def _logical_to_physical_rect(self, logical_rect: QRect) -> QRect:
        x = int(round(logical_rect.x() * self._dpr))
        y = int(round(logical_rect.y() * self._dpr))
        w = int(round(logical_rect.width() * self._dpr))
        h = int(round(logical_rect.height() * self._dpr))
        bounds = QRect(0, 0, self._desktop_pixmap.width(), self._desktop_pixmap.height())
        return QRect(x, y, w, h).intersected(bounds)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Draw the frozen screenshot across the overlay
        painter.drawPixmap(0, 0, self._desktop_pixmap)

        sel = self._selection_rect_logical()

        # 2. Draw translucent dimming mask outside the selected region
        overlay_path = QPainterPath()
        overlay_path.addRect(QRectF(self.rect()))
        if not sel.isEmpty():
            sel_path = QPainterPath()
            sel_path.addRect(QRectF(sel))
            overlay_path = overlay_path.subtracted(sel_path)

        painter.fillPath(overlay_path, QColor(10, 14, 23, 135))

        # 3. Hairline crosshair guides before dragging
        if not self._dragging and self._cursor_pos.x() >= 0:
            guide_pen = QPen(QColor(56, 189, 248, 120), 1, Qt.PenStyle.DashLine)
            painter.setPen(guide_pen)
            painter.drawLine(self._cursor_pos.x(), 0, self._cursor_pos.x(), self.height())
            painter.drawLine(0, self._cursor_pos.y(), self.width(), self._cursor_pos.y())

        # 4. Selection border, corner ticks, and live pixel dimension pill
        if not sel.isEmpty():
            border_pen = QPen(QColor("#38bdf8"), 2)
            painter.setPen(border_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            # Accent corner ticks
            tick_len = min(12, sel.width() // 3, sel.height() // 3)
            if tick_len >= 4:
                tick_pen = QPen(QColor("#ffffff"), 3)
                painter.setPen(tick_pen)
                l, t, r, b = sel.left(), sel.top(), sel.right(), sel.bottom()
                # Top-left
                painter.drawLine(l, t, l + tick_len, t)
                painter.drawLine(l, t, l, t + tick_len)
                # Top-right
                painter.drawLine(r, t, r - tick_len, t)
                painter.drawLine(r, t, r, t + tick_len)
                # Bottom-left
                painter.drawLine(l, b, l + tick_len, b)
                painter.drawLine(l, b, l, b - tick_len)
                # Bottom-right
                painter.drawLine(r, b, r - tick_len, b)
                painter.drawLine(r, b, r, b - tick_len)

            # Dimension badge (exact physical pixels)
            phys = self._logical_to_physical_rect(sel)
            dim_text = f"{phys.width()} × {phys.height()} px"
            self._draw_badge(painter, dim_text, sel)

        # 5. Subtle instruction bar at top of primary screen
        self._draw_instruction_banner(painter)
        painter.end()

    def _draw_badge(self, painter: QPainter, text: str, sel: QRect) -> None:
        font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        text_w = fm.horizontalAdvance(text)
        text_h = fm.height()

        pad_x, pad_y = 10, 5
        badge_w = text_w + pad_x * 2
        badge_h = text_h + pad_y * 2

        # Position above selection if space permits, otherwise inside top-left or below
        bx = sel.left()
        by = sel.top() - badge_h - 8
        if by < 8:
            by = sel.bottom() + 8
        if by + badge_h > self.height() - 8:
            by = sel.top() + 8
        if bx + badge_w > self.width() - 8:
            bx = max(8, self.width() - badge_w - 8)

        badge_rect = QRectF(float(bx), float(by), float(badge_w), float(badge_h))
        painter.setPen(QPen(QColor("#38bdf8"), 1))
        painter.setBrush(QColor(15, 23, 42, 230))
        painter.drawRoundedRect(badge_rect, 6, 6)

        painter.setPen(QColor("#f8fafc"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_instruction_banner(self, painter: QPainter) -> None:
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            p_geo = primary.geometry()
            center_x = p_geo.x() - self._virtual_rect.x() + p_geo.width() // 2
            top_y = p_geo.y() - self._virtual_rect.y() + 20
        else:
            center_x = self.width() // 2
            top_y = 20

        hint = "Click and drag to select capture region  •  Release to confirm  •  Esc or Right-click to cancel"
        font = QFont("Segoe UI", 10, QFont.Weight.Medium)
        painter.setFont(font)
        fm = QFontMetrics(font)
        w = fm.horizontalAdvance(hint) + 32
        h = fm.height() + 14
        rect = QRectF(float(center_x - w // 2), float(top_y), float(w), float(h))

        painter.setPen(QPen(QColor(148, 163, 184, 90), 1))
        painter.setBrush(QColor(15, 23, 42, 215))
        painter.drawRoundedRect(rect, 10, 10)
        painter.setPen(QColor("#e2e8f0"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, hint)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            self._dragging = True
            self._origin = pos
            self._current = pos
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        self._cursor_pos = pos
        if self._dragging:
            self._current = pos
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._current = event.position().toPoint()
        sel = self._selection_rect_logical()
        self._dragging = False

        phys = self._logical_to_physical_rect(sel)
        if phys.width() < self.MIN_SELECTION_PX or phys.height() < self.MIN_SELECTION_PX:
            # Too small — let user try dragging again without dismissing
            self.update()
            return

        cropped = self._desktop_pixmap.copy(phys)
        cropped.setDevicePixelRatio(1.0)
        self._finished = True
        self.hide()
        self.regionCaptured.emit(cropped)
        self.deleteLater()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Ensure cancellation signal always fires if closed externally (e.g. Alt+F4)
        if not self._finished:
            self._finished = True
            self._dragging = False
            self.captureCancelled.emit()
        super().closeEvent(event)

    def _cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._dragging = False
        self.hide()
        self.captureCancelled.emit()
        self.deleteLater()
