"""Reading a fixed issue order must not reshuffle when articles become read."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from zhigeng.store import Store
from zhigeng.engine import Engine
from zhigeng.ui import MainWindow


class EditorialNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.store.set_ui_state("assistant_expanded", False)
        rows = [{"id":f"edition-{i}","title":f"测试阅读文章 {i}","source_id":1,"source_name":"测试",
                 "summary":"可阅读的实际摘要。" * 35,"category":"时事","saved":True,
                 "published_at":"2026-11-28T08:00:00+08:00","fetched_at":"2026-11-28T08:00:00+08:00"} for i in range(16)]
        self.store.put_items(rows)
        self.store.save_digest({"id":"issue","title":"测试期刊","created_at":"2026-11-28T08:00:00+08:00",
                                "item_ids":[row["id"] for row in rows],"status":"ready","slot_key":""})
        self.secrets=patch("zhigeng.ui.get_secret",return_value="")
        self.secrets.start()
        self.backend_secrets = patch("zhigeng.credentials.get_secret", return_value="")
        self.backend_secrets.start()
        self.addCleanup(self.backend_secrets.stop)
        self.window=MainWindow(self.store,Engine(self.store),auto_start=False)
        self.window.resize(1180,820)
        self.window.show()
        self.settle()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(50)
        deadline=time.monotonic()+2
        while self.window._position_pending and time.monotonic()<deadline:
            QTest.qWait(10)
        self.app.processEvents()

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        self.app.processEvents()
        self.secrets.stop()
        self.temp.cleanup()

    def ids(self):
        return [str(w.property("articleId")) for i in range(self.window.feed_layout.count())
                if (w:=self.window.feed_layout.itemAt(i).widget()) is not None and w.property("articleId")]

    def test_reading_queue_is_frozen_and_updates_ai_article_context(self):
        initial=self.ids()
        with patch.object(self.window,"fetch_article_summary") as fetch:
            self.window.open_article(initial[2]);self.settle()
            first=self.window._reader_dialog
            self.window._step_reader(1);self.settle()
            self.assertEqual(self.window._reader_dialog.item_id,initial[3])
            self.assertEqual(self.window._assistant_context_id,initial[3])
            self.assertEqual(self.window._reader_queue,initial)
            self.window._step_reader(-1);self.settle()
            self.assertEqual(self.window._reader_dialog.item_id,initial[2])
            self.assertIsNot(self.window._reader_dialog,first)
            # These source fixtures are below 1000 characters. Queue navigation
            # stays frozen while the complete short source displays locally.
            fetch.assert_not_called()
        self.window._close_reader();self.settle()
        self.assertEqual(self.ids(),initial)
        self.assertFalse(self.window._reader_queue)

    def test_directory_switch_and_boundary_navigation(self):
        initial=self.ids()
        self.window.open_article(initial[0]);self.settle()
        self.window._step_reader(-1)
        self.assertEqual(self.window._reader_dialog.item_id,initial[0])
        self.window._reader_dialog.article_requested.emit(initial[-1]);self.settle()
        self.assertEqual(self.window._reader_dialog.item_id,initial[-1])
        self.window._step_reader(1)
        self.assertEqual(self.window._reader_dialog.item_id,initial[-1])
        self.window._close_reader();self.settle()

    def test_multiple_reads_return_to_original_unread_neighbor(self):
        initial=self.ids()
        self.window.resize(920,820);self.settle()
        def card(id_):
            return next(self.window.feed_layout.itemAt(i).widget() for i in range(self.window.feed_layout.count())
                        if self.window.feed_layout.itemAt(i).widget() and self.window.feed_layout.itemAt(i).widget().property("articleId")==id_)
        target,anchor=initial[7],initial[9]
        bar=self.window.feed_scroll.verticalScrollBar()
        bar.setValue(card(target).y()+10);self.settle()
        before=card(anchor).y()-bar.value()
        self.window.open_article(target);self.settle()
        self.window._step_reader(1);self.settle()
        self.window._close_reader();self.settle()
        self.assertAlmostEqual(card(anchor).y()-bar.value(),before,delta=4)

    def test_right_click_navigation_returns_to_original_unread_neighbor(self):
        initial = self.ids()
        self.window.resize(920, 820)
        self.settle()
        def card(item_id):
            return next(self.window.feed_layout.itemAt(i).widget() for i in range(self.window.feed_layout.count())
                        if self.window.feed_layout.itemAt(i).widget()
                        and self.window.feed_layout.itemAt(i).widget().property("articleId") == item_id)
        def choose(name):
            viewport = self.window._reader_dialog.browser.viewport()
            point = QPoint(12, 12)
            event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, viewport.mapToGlobal(point))
            self.app.sendEvent(viewport, event)
            self.app.processEvents()
            menu = self.app.activePopupWidget()
            self.assertIsInstance(menu, QMenu)
            action = next(action for action in menu.actions() if action.objectName() == name)
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
            self.settle()
        bar = self.window.feed_scroll.verticalScrollBar()
        bar.setValue(card(initial[7]).y() + 10)
        self.settle()
        before = card(initial[9]).y() - bar.value()
        self.window.open_article(initial[7])
        self.settle()
        choose("readerContextNext")
        self.assertEqual(self.window._reader_dialog.item_id, initial[8])
        choose("readerContextPrevious")
        self.assertEqual(self.window._reader_dialog.item_id, initial[7])
        choose("readerContextBack")
        self.assertIsNone(self.window._reader_dialog)
        self.assertEqual(self.window.stack.currentIndex(), 0)
        self.assertAlmostEqual(card(initial[9]).y() - bar.value(), before, delta=4)

    def test_view_choice_survives_reload_and_never_changes_article_flags(self):
        before=[(item["id"],item["read"]) for item in self.store.list_items()]
        self.window.view_mode.setCurrentIndex(self.window.view_mode.findData("single"));self.settle()
        self.assertEqual(self.store.get_ui_state("feed_view_mode_v018"),"single")
        self.assertEqual(self.window.feed_layout.breakpoint,100000)
        self.window.reload_all();self.settle()
        self.assertEqual(before,[(item["id"],item["read"]) for item in self.store.list_items()])
        self.window.view_mode.setCurrentIndex(self.window.view_mode.findData("newspaper"));self.settle()
        self.assertEqual(self.window.feed_layout.breakpoint,760)

    def test_opening_new_article_from_assistant_keeps_original_return_anchor(self):
        self.window.resize(920,820);self.settle()
        initial=self.ids()
        def card(id_):
            return next(self.window.feed_layout.itemAt(i).widget() for i in range(self.window.feed_layout.count())
                        if self.window.feed_layout.itemAt(i).widget() and self.window.feed_layout.itemAt(i).widget().property("articleId")==id_)
        bar=self.window.feed_scroll.verticalScrollBar()
        bar.setValue(card(initial[7]).y()+10);self.settle()
        before=card(initial[9]).y()-bar.value()
        self.window.open_article(initial[7]);self.settle()
        new_id=self.window.engine.import_article("后来找到的文章","https://example.org/new","这篇文章有可阅读的正文和摘要。"*20)
        self.window.open_article(new_id);self.settle()
        self.assertEqual(self.window._reader_queue,initial+[new_id])
        self.window._close_reader();self.settle()
        self.assertAlmostEqual(card(initial[9]).y()-bar.value(),before,delta=4)


if __name__=="__main__":
    unittest.main()
