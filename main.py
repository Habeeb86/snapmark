"""
Entry point for SnapMark — Screen Capture & Object-Based Image Annotation (PyQt6).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from main_window import MainWindow


def main() -> int:
    # Enable crisp fractional HiDPI scaling across monitors
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("SnapMark")
    app.setOrganizationName("SnapMark")
    # Keep app alive in System Tray when the user closes the window
    app.setQuitOnLastWindowClosed(False)

    icon_path = Path(__file__).resolve().parent / "snapmark.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
