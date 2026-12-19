"""One local window per data directory. A wake succeeds once it is visible."""
import ctypes
import logging
import os

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalSocket


def forward_request(name, quit_requested):
    client = QLocalSocket()
    client.connectToServer(name)
    if not client.waitForConnected(1500):
        logging.warning("Could not connect to desktop instance: %s", client.errorString())
        return False
    if os.name == "nt" and not quit_requested:
        # Pass the foreground permission of a user-initiated launch to the
        # actual pipe server, so Windows may activate its existing window.
        pid = ctypes.c_ulong()
        pipe = ctypes.c_void_p(int(client.socketDescriptor()))
        if ctypes.windll.kernel32.GetNamedPipeServerProcessId(pipe, ctypes.byref(pid)):
            ctypes.windll.user32.AllowSetForegroundWindow(pid)
    client.write(b"quit" if quit_requested else b"show")
    client.flush()
    # During startup the owner may still be constructing the UI. Keep the
    # connection open until it processes the command and returns one byte.
    if not client.bytesAvailable():
        client.waitForReadyRead(8000)
    accepted = bytes(client.read(1)) == b"1"
    if not accepted:
        logging.warning("Desktop did not confirm %s", "quit" if quit_requested else "show")
    client.close()
    return accepted


def serve_requests(server, window):
    def handle(client):
        def receive():
            if client.bytesAvailable() < 4:
                return
            command = bytes(client.read(4))
            quitting = command == b"quit"
            ok = quitting or (command == b"show" and window.show_from_tray())
            client.write(b"1" if ok else b"0")
            client.flush()
            client.disconnectFromServer()
            if quitting:
                QTimer.singleShot(0, window.quit_app)

        client.disconnected.connect(client.deleteLater)
        client.readyRead.connect(receive)
        receive()

    def drain():
        while server.hasPendingConnections():
            handle(server.nextPendingConnection())

    server.newConnection.connect(drain)
    drain()
