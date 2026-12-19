import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from PySide6.QtWidgets import QApplication
from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow
from zhigeng.reader_view import ArticleReaderDialog


class SummaryRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.engine = Engine(self.store)
        with patch("zhigeng.ui.get_secret", return_value=""):
            self.window = MainWindow(self.store, self.engine, auto_start=False)
        self.item = {"id":"empty", "title":"只有标题的新闻", "url":"https://example.org/article", "summary":"", "reason":"关注这个领域", "content_scope":"title_only", "fetched_at":"2026-11-28T00:00:00+08:00"}
        self.store.put_items([self.item])

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def test_open_empty_article_automatically_starts_summary_without_preferences_change(self):
        with patch.object(self.window, "fetch_article_summary") as fetch, patch.object(self.window, "save_preferences") as save:
            self.window.open_article("empty")
            fetch.assert_called_once_with("empty")
            save.assert_not_called()
        self.assertTrue(self.store.get_item("empty")["read"])
        self.assertIs(self.window.stack.currentWidget(), self.window._reader_dialog)
        self.window._close_reader()
        self.assertIsNone(self.window._reader_dialog)

    def test_late_result_and_error_do_not_replace_another_open_article(self):
        dialog = ArticleReaderDialog(dict(self.item, id="other"), Mock(), self.window)
        self.window._reader_dialog = dialog
        self.window._task_kind = "article_summary"
        self.window._task_summary_id = "empty"
        with patch.object(dialog, "show_content") as render, patch.object(dialog, "show_content_error") as error:
            self.window._worker_done({"item_id":"empty", "item":self.item, "status":"unavailable"})
            self.window._worker_failed("原来的文章暂不可用")
            render.assert_not_called()
            error.assert_not_called()
        self.window._reader_dialog = None
        dialog.deleteLater()

    def test_busy_fetch_queues_current_article_and_does_not_launch_second_worker(self):
        dialog = ArticleReaderDialog(self.item, Mock(), self.window)
        self.window._reader_dialog = dialog
        self.window.busy = True
        with patch.object(self.window, "_start_worker") as start:
            self.window.fetch_article_summary("empty", force=True)
            start.assert_not_called()
        self.assertEqual(self.window._pending_summary_id, "empty")
        self.assertTrue(self.window._pending_summary_force)
        with patch("zhigeng.ui.QTimer.singleShot") as later:
            self.window._worker_finished()
            later.assert_called_once()
        self.window._reader_dialog = None
        dialog.deleteLater()
