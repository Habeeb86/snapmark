"""
Single-instance guard using Qt's QLocalServer / QLocalSocket.

Prevents multiple SnapMark processes from running simultaneously (and avoids
duplicate System Tray icons). When a second instance is launched, it signals
the existing running instance to restore its window to the foreground and exits.
"""

from __future__ import annotations

import time
from typing import Callable

from PyQt6.QtCore import QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_SERVER_NAME = "Habeeb86_SnapMark_SingleInstance_v1"


class SingleInstanceGuard(QObject):
    """Ensures only one instance of SnapMark runs per user session."""

    def __init__(
        self,
        server_name: str = DEFAULT_SERVER_NAME,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._server_name = server_name
        self._server: QLocalServer | None = None
        self._on_activate: Callable[[], None] | None = None

    def try_notify_existing(self, message: bytes = b"SHOW\n", timeout_ms: int = 350) -> bool:
        """
        Attempt to connect to an already-running instance and send `message`.
        Returns True if another instance is active and was notified.
        """
        sock = QLocalSocket()
        sock.connectToServer(self._server_name)
        if sock.waitForConnected(timeout_ms):
            sock.write(message)
            sock.flush()
            sock.waitForBytesWritten(300)
            sock.disconnectFromServer()
            return True
        return False

    def acquire(
        self,
        on_activate: Callable[[], None] | None = None,
        wait_for_release_s: float = 0.0,
    ) -> bool:
        """
        Acquire the single-instance lock.

        If `wait_for_release_s > 0` (e.g. during an in-app update restart), polls
        briefly for the previous process to finish exiting instead of notifying it.

        Returns:
            True if this process now owns the single-instance lock.
            False if another instance is already running (and was asked to show itself).
        """
        self._on_activate = on_activate

        if wait_for_release_s > 0.0:
            deadline = time.monotonic() + wait_for_release_s
            while time.monotonic() < deadline:
                sock = QLocalSocket()
                sock.connectToServer(self._server_name)
                if not sock.waitForConnected(120):
                    break
                sock.disconnectFromServer()
                time.sleep(0.12)
        else:
            if self.try_notify_existing():
                return False

        # Clean up any stale pipe/socket from a prior crash and start listening
        QLocalServer.removeServer(self._server_name)
        server = QLocalServer(self)
        if not server.listen(self._server_name):
            # Another process beat us to it right as we checked
            if self.try_notify_existing():
                return False
            return True

        server.newConnection.connect(self._handle_new_connection)
        self._server = server
        return True

    def _handle_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            client.waitForReadyRead(200)
            _ = bytes(client.readAll())
            client.disconnectFromServer()
            client.deleteLater()
            if self._on_activate is not None:
                self._on_activate()

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        QLocalServer.removeServer(self._server_name)
