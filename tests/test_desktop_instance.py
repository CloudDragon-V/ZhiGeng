"""Exercise the real local socket using an isolated, deliberately busy owner."""
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication

from zhigeng.desktop_instance import serve_requests


class DesktopInstanceTests(unittest.TestCase):
    def test_early_request_waits_for_visible_window(self):
        app = QApplication.instance() or QApplication([])
        name = "zg-test-" + uuid.uuid4().hex
        server = QLocalServer()
        self.assertTrue(server.listen(name))
        self.addCleanup(server.close)
        owner = FakeWindow()
        # Run a separate process, as in a second desktop shortcut launch.
        command = [sys.executable, "-c", """
import sys
from PySide6.QtCore import QCoreApplication
from zhigeng.desktop_instance import forward_request
app = QCoreApplication([])
sys.exit(0 if forward_request(sys.argv[1], False) else 1)
""", name]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        for visible in (True, False):
            owner.visible = visible
            with subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1],
                                  creationflags=flags) as process:
                try:
                    if not owner.wakes:
                        self.assertTrue(server.waitForNewConnection(5000)[0])
                        time.sleep(1.6)
                        self.assertIsNone(process.poll())
                        serve_requests(server, owner)
                    end = time.monotonic() + 10
                    while process.poll() is None and time.monotonic() < end:
                        app.processEvents()
                        time.sleep(.01)
                    self.assertEqual(process.poll(), 0 if visible else 1)
                finally:
                    if process.poll() is None:
                        process.kill()
        self.assertEqual(owner.wakes, 2)


class FakeWindow:
    wakes = 0

    def show_from_tray(self):
        self.wakes += 1
        return self.visible
