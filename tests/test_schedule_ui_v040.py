"""Replay failed editions through the desktop timer with no network or credentials."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from zhigeng.ai import AIError
from zhigeng.engine import Engine
from zhigeng.schedule import SHANGHAI
from zhigeng.sources import build_item
from zhigeng.store import Store
from zhigeng.ui import MainWindow


START = datetime(2026, 12, 18, 8, tzinfo=SHANGHAI)
MORNING = "2026-12-18:morning"


class ScheduleUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root)
        self.store.save_settings(dict(autostart=False, schedule_enabled=True, ai_enabled=True))
        self.now = self.enterContext(patch("zhigeng.ui.now_shanghai", return_value=START))
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value="fixture"))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS lookup")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Unexpected connection")))
        self.fetch = self.enterContext(patch("zhigeng.engine.fetch_source", return_value=[]))
        self.curate = self.enterContext(patch("zhigeng.ai.curate", side_effect=AIError("模拟生成失败")))

    @contextmanager
    def reader(self):
        store = Store(self.root)
        window = MainWindow(store, Engine(store), auto_start=False)
        try:
            window.show()
            self.app.processEvents()
            with patch.object(window.tray, "showMessage") as notice:
                yield window, notice
        finally:
            window.timer.stop()
            if window.worker:
                window.worker.wait(5000)
                self.app.processEvents()
            window.tray.hide()
            window.hide()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_legacy_failure_history_survives_startup_ticks_and_restart(self):
        for i in range(19):
            self.store.save_digest(dict(id=f"failed-{i}", title="早间简报", slot_key=MORNING,
                created_at=(START + timedelta(minutes=11 * i)).isoformat(), status="failed",
                item_ids=[], ai_generation_failed=10 if i < 17 else 0))
        self.now.return_value = START + timedelta(hours=3, minutes=30)
        with self.reader() as (window, notice), patch.object(window, "fetch_briefs") as request:
            window._startup()
            for _ in range(24):
                self.now.return_value += timedelta(seconds=30)
                window.timer.timeout.emit()
            request.assert_not_called()
            notice.assert_not_called()
        with self.reader() as (window, notice), patch.object(window, "fetch_briefs") as request:
            window._startup()
            request.assert_not_called()
            self.now.return_value = START.replace(hour=20)
            window.timer.timeout.emit()
            self.now.return_value = START + timedelta(days=1)
            window.timer.timeout.emit()
            self.assertEqual(request.call_args_list, [
                call(slot_key="2026-12-18:evening", notify=True),
                call(slot_key="2026-12-19:morning", notify=True)])
            notice.assert_not_called()
        self.assertNotIn(MORNING, self.store.completed_slots())
        self.assertEqual(len(self.store.list_digests(limit=None)), 19)

    def test_new_failure_stays_failed_without_notification_or_retry_and_manual_fetch_works(self):
        source = self.store.list_sources()[0]
        text = "图书馆延长周末开放时间，并在二楼阅览室新增八十个座位，借阅窗口和自习区晚间照常开放。" * 6
        row = build_item(source, "市图书馆试行周末延长开放", "https://example.org/library", text)
        self.fetch.return_value = [dict(row, content_scope="source_full_text", source_content=text)]
        with self.reader() as (window, notice), patch.object(window.store, "list_sources", return_value=[source]):
            window._startup()
            deadline = monotonic() + 8
            while window.busy and monotonic() < deadline:
                QTest.qWait(10)
            self.assertFalse(window.busy)
            self.fetch.assert_called_once()
            self.curate.assert_called_once()
            issue, = window.store.list_digests()
            self.assertEqual((issue["slot_key"], issue["status"], issue["item_ids"]), (MORNING, "failed", []))
            self.assertNotIn(MORNING, window.store.completed_slots())
            self.now.return_value += timedelta(minutes=11)
            with patch("zhigeng.ui.time") as clock, patch.object(window, "fetch_briefs") as request:
                clock.monotonic.return_value = monotonic() + 660
                window.timer.timeout.emit()
                request.assert_not_called()
            with patch.object(window, "_start_manual_fetch") as manual:
                window.focus_fetch_button.click()
                manual.assert_called_once_with()
                self.assertFalse(window._task_slot)
            notice.assert_not_called()
