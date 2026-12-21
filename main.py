"""
Entry point for SnapMark — Screen Capture & Object-Based Image Annotation (PyQt6).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from main_window import MainWindow
from single_instance import SingleInstanceGuard

APP_USER_MODEL_ID = "Habeeb86.SnapMark.Desktop.1"


def _set_windows_app_id() -> None:
    """
    Assign a dedicated Windows AppUserModelID before QApplication starts so the
    Windows Taskbar displays SnapMark's own icon instead of pythonw.exe's icon.
    """
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def main() -> int:
    _set_windows_app_id()

    # Enable crisp fractional HiDPI scaling across monitors
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("SnapMark")
    app.setOrganizationName("SnapMark")
    # Keep app alive in System Tray when the user closes the window
    app.setQuitOnLastWindowClosed(False)

    # Enforce single running instance (prevents duplicate apps & duplicate tray icons)
    after_update = "--after-update" in sys.argv
    guard = SingleInstanceGuard()
    window_ref: list[MainWindow] = []

    def activate_existing() -> None:
        if window_ref:
            window_ref[0].restore_from_tray()

    if not guard.acquire(
        on_activate=activate_existing,
        wait_for_release_s=3.5 if after_update else 0.0,
    ):
        # Another instance is already running and has been brought to the front
        return 0

    app.aboutToQuit.connect(guard.release)

    icon_path = Path(__file__).resolve().parent / "snapmark.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window_ref.append(window)
    # When auto-started on Windows boot (`--minimized`), stay quietly in System Tray
    if "--minimized" not in sys.argv:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
