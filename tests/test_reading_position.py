"""Returning from the embedded reader preserves the surrounding reading place."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import time
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QTimer, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow


class ReadingPositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.store.set_ui_state("assistant_expanded", False)
        self.engine = Engine(self.store)
        rows = []
        for index in range(36):
            body = "这是阅读位置测试的正文，用于检查关闭文章后的页面位置。" * (3 + index % 3)
            rows.append({"id":f"article-{index:02}", "title":f"阅读位置测试第 {index} 篇", "summary":body,
                         "ai_summary":body, "source_id":1, "source_name":"本地测试资料", "category":"时事",
                         "content_scope":"source_summary", "fetched_at":"2026-11-28T08:00:00+08:00",
                         "published_at":"2026-11-28T08:00:00+08:00", "saved":True, "read":False})
        self.store.put_items(rows)
        self.store.save_digest({"id":"reading-place", "title":"本地测试简报", "created_at":"2026-11-28T08:00:00+08:00",
                                "item_ids":[row["id"] for row in rows], "status":"ready", "slot_key":""})
        self.key_patch = patch("zhigeng.ui.get_secret", return_value="")
        self.key_patch.start()
        self.window = MainWindow(self.store, self.engine, auto_start=False)
        self.window._allow_system_changes = False
        self.window.resize(1180, 820)
        self.window.show()
        self.settle()

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        self.settle()
        self.key_patch.stop()
        self.temp.cleanup()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(45)
        self.app.processEvents()

    def cards(self, layout=None):
        layout = layout or self.window.feed_layout
        return [layout.itemAt(index).widget() for index in range(layout.count())
                if layout.itemAt(index).widget() is not None and layout.itemAt(index).widget().objectName()=="card"]

    def card(self, item_id, layout=None):
        return next(card for card in self.cards(layout) if card.property("articleId")==item_id)

    def scroll_for(self, layout):
        current = layout.parentWidget()
        while current is not None and not isinstance(current, QScrollArea):
            current = current.parentWidget()
        self.assertIsInstance(current, QScrollArea)
        return current

    def offset(self, item_id, scroll=None, layout=None):
        scroll = scroll or self.window.feed_scroll
        return self.card(item_id, layout).y() - scroll.verticalScrollBar().value()

    def open_and_close(self, target, during=None):
        item_id = target.property("articleId")
        target.setFocus()
        self.settle()
        errors = []
        def finish_reading():
            dialog = self.window._reader_dialog
            try:
                self.assertIsNotNone(dialog)
                self.assertEqual(dialog.item_id, item_id)
                self.assertIs(self.window.stack.currentWidget(), dialog)
                self.assertIsNone(self.app.activeModalWidget())
                if during:
                    during(dialog)
            except BaseException as error:
                errors.append(error)
            finally:
                if dialog:
                    dialog.accept()
        QTimer.singleShot(30, finish_reading)
        with patch.object(sys, "excepthook", side_effect=lambda kind, value, trace: errors.append(value)):
            target.open_reader()
            self.settle()
            # The embedded reader returns immediately. Its 30 ms close timer
            # rebuilds cards and schedules two layout restores, which can cross
            # the fixed 45 ms wait under a full-suite workload. Start the next
            # user gesture only after that asynchronous transition has settled.
            deadline = time.monotonic() + 3
            while (self.window._reader_dialog is not None or self.window._position_pending) and not errors and time.monotonic() < deadline:
                QTest.qWait(5)
            self.assertIsNone(self.window._reader_dialog)
            self.assertFalse(self.window._position_pending, "reading position restoration did not finish")
        if errors:
            raise errors[0]

    def test_return_keeps_read_article_in_original_slot(self):
        target = self.cards()[8]
        anchor = self.cards()[7]
        target_id, anchor_id = target.property("articleId"), anchor.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(anchor.y()+15)
        self.settle()
        before = self.offset(anchor_id)
        self.open_and_close(target)
        self.assertAlmostEqual(self.offset(anchor_id), before, delta=3)
        self.assertEqual(self.cards()[8].property("articleId"), target_id)
        self.assertTrue(self.store.get_item(target_id)["read"])
        self.assertGreater(self.window.feed_scroll.verticalScrollBar().value(), 100)

    def test_existing_body_without_ai_is_read_locally_until_explicit_edit(self):
        target = self.cards()[8]
        item_id = target.property("articleId")
        self.store.update_article_content(item_id, {"article_content": "已保存的有效正文介绍了设备范围和配置方法，明确列出应用调用接口需要的权限、返回数据格式和现场测试中发现的限制。"})
        with patch.object(self.window, "fetch_article_summary") as fetch:
            self.open_and_close(target)
            fetch.assert_not_called()
            self.open_and_close(self.card(item_id), lambda dialog: dialog.summary_button.click())
        fetch.assert_called_once_with(item_id, force=True)

    def test_recent_failed_edit_does_not_repeat_on_every_open(self):
        target = self.cards()[8]
        item_id = target.property("articleId")
        self.store.update_article_content(item_id, {"article_content": "已保存的有效正文介绍了设备范围和配置方法，明确列出应用调用接口需要的权限、返回数据格式和现场测试中发现的限制。"})
        self.store.record_summary_attempt(item_id, "failed")
        with patch.object(self.window, "fetch_article_summary") as fetch:
            self.open_and_close(target)
        fetch.assert_not_called()

    def test_single_column_return_keeps_next_unread_article_in_same_viewport_place(self):
        self.window.resize(920, 820)
        self.settle()
        target, anchor = self.cards()[8:10]
        target_id, anchor_id = target.property("articleId"), anchor.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(target.y()+15)
        self.settle()
        before = self.offset(anchor_id)
        self.open_and_close(target)
        self.assertAlmostEqual(self.offset(anchor_id), before, delta=3)
        self.assertEqual(self.cards()[8].property("articleId"), target_id)

    def test_summary_completed_while_reader_open_preserves_surrounding_article(self):
        self.window.resize(920, 820)
        self.settle()
        target, anchor = self.cards()[8:10]
        target_id, anchor_id = target.property("articleId"), anchor.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(target.y()+15)
        self.settle()
        before = self.offset(anchor_id)
        def completed(dialog):
            self.store.update_item_ai(target_id, "补全后的长摘要包含更多背景与细节。"*35, "时事", "知道就好", "正常")
            self.window._task_kind = "article_summary"
            self.window._task_summary_id = target_id
            self.window._worker_done({"item_id":target_id, "item":self.store.get_item(target_id), "status":"ready"})
            self.settle()
        self.open_and_close(target, completed)
        self.assertAlmostEqual(self.offset(anchor_id), before, delta=3)

    def test_saved_page_return_restores_its_own_scroll_position(self):
        self.window.navigate(1)
        self.settle()
        layout = self.window.saved_layout
        scroll = self.scroll_for(layout)
        target = self.cards(layout)[9]
        item_id = target.property("articleId")
        scroll.verticalScrollBar().setValue(target.y()+12)
        self.settle()
        before = self.offset(item_id, scroll, layout)
        self.open_and_close(target)
        self.assertEqual(self.window.stack.currentIndex(), 1)
        self.assertAlmostEqual(self.offset(item_id, scroll, layout), before, delta=3)

    def test_late_summary_after_return_does_not_pull_user_back_to_old_reading_place(self):
        target = self.cards()[8]
        target_id = target.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(target.y()+10)
        self.settle()
        self.open_and_close(target)
        new_anchor = self.cards()[17]
        new_id = new_anchor.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(new_anchor.y()+18)
        self.settle()
        before = self.offset(new_id)
        self.store.update_item_ai(target_id, "迟到的长摘要。"*90, "时事", "知道就好", "正常")
        self.window._task_kind = "article_summary"
        self.window._task_summary_id = target_id
        self.window._worker_done({"item_id":target_id, "item":self.store.get_item(target_id), "status":"ready"})
        self.settle()
        self.assertAlmostEqual(self.offset(new_id), before, delta=3)

    def test_load_more_keeps_the_current_article_and_scroll_place(self):
        self.window._feed_limit = 16
        self.window.render_feed()
        self.settle()
        anchor = self.cards()[9]
        item_id = anchor.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(anchor.y()+15)
        self.settle()
        before = self.offset(item_id)
        self.window.load_more_briefs()
        self.settle()
        self.assertEqual(len(self.cards()),36)
        self.assertAlmostEqual(self.offset(item_id),before,delta=3)

    def test_repeated_open_and_close_uses_each_new_reading_place(self):
        self.window.resize(920, 820)
        self.settle()
        for index in (8, 13, 5):
            target, anchor = self.cards()[index:index+2]
            target_id = target.property("articleId")
            anchor_id = anchor.property("articleId")
            self.window.feed_scroll.verticalScrollBar().setValue(target.y()+15)
            self.settle()
            before = self.offset(anchor_id)
            self.open_and_close(target)
            self.assertAlmostEqual(self.offset(anchor_id), before, delta=3)
            self.assertTrue(self.store.get_item(target_id)["read"])

    def test_reopening_an_already_read_article_does_not_return_to_old_unread_place(self):
        target = self.cards()[8]
        item_id = target.property("articleId")
        self.window.feed_scroll.verticalScrollBar().setValue(target.y()+15)
        self.settle()
        self.open_and_close(target)
        read_card = self.card(item_id)
        self.window.feed_scroll.verticalScrollBar().setValue(read_card.y())
        self.settle()
        before = self.offset(item_id)
        self.open_and_close(read_card)
        self.assertAlmostEqual(self.offset(item_id), before, delta=3)
        self.assertEqual(self.cards()[8].property("articleId"), item_id)

    def test_new_viewport_gesture_wins_over_pending_restore(self):
        scroll = self.window.feed_scroll
        bar = scroll.verticalScrollBar()
        bar.setValue(self.cards()[8].y() + 15)
        self.settle()
        old_position = bar.value()
        bookmark = self.window._capture_view("feed")
        self.window._restore_view("feed", bookmark)
        # A new real Qt input gesture arrives before the old queued restoration.
        QTest.mousePress(scroll.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(3, 3))
        new_position = self.cards()[17].y() + 12
        bar.setValue(new_position)
        QTest.mouseRelease(scroll.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(3, 3))
        self.settle()
        self.assertGreater(new_position, old_position)
        self.assertEqual(bar.value(), new_position)
        self.assertNotIn("feed", self.window._position_pending)


if __name__ == "__main__":
    unittest.main()
