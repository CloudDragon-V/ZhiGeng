"""Bound work by the published reading list, without machine-specific limits."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from zhigeng import store
from zhigeng.engine import Engine
from zhigeng.ui import MainWindow


class ReadingWorkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = store.Store(Path(folder.name))
        self.db.save_settings({"autostart": False, "schedule_enabled": False, "ai_enabled": False})
        self.body = "工作人员在同一地点记录水位和岸线变化，利用过去十年的观测资料比对不同季节降水给河床带来的影响。"
        self.rows = [dict(id=str(i), title=f"水位观测第{i}期", category="时事", summary=self.body,
                          fetched_at="2026-12-10T10:00:00+08:00") for i in range(900)]
        self.rows[7]["summary"] = "只有标题"
        self.db.put_items(self.rows)
        self.db.save_digest(dict(id="old", item_ids=["7", "42", "4"], created_at="2026-12-10"))
        self.db.save_digest(dict(id="new", item_ids=["4", "3", "6", "missing"], created_at="2026-12-12"))
        self.db.set_item_flags("6", dismissed=True)

    def test_only_published_visible_content_checked_and_changed_entry_rechecked(self):
        with patch.object(store, "content_issue", wraps=store.content_issue) as checked:
            page, ids, total = self.db.brief_page(limit=2, content_only=True)
            self.assertEqual((ids, total), (["4", "3", "42"], 4))
            self.assertEqual([r["id"] for r in page], ids[:2])
            self.assertEqual(checked.call_count, 4)
            self.assertEqual(self.db.count_brief_items(content_only=True), 3)
            self.assertEqual(checked.call_count, 4)
            # A second writer must not leave a stale decision in the reader.
            other = store.Store(self.db.data_dir)
            other.update_article_content("7", {"article_content": self.body})
            self.assertEqual(self.db.count_brief_items(content_only=True), 4)
            self.assertEqual(checked.call_count, 5)
        self.assertEqual([x["id"] for x in self.db.items_by_ids(["42", "3", "4", "3"])], ["42", "3", "4"])

    def test_card_identity_and_open_comments_survive_unrelated_edits(self):
        app = QApplication.instance() or QApplication([])
        with patch("zhigeng.ui.get_secret", return_value=""):
            window = MainWindow(self.db, Engine(self.db), auto_start=False)
        def card(index):
            return window.feed_layout.itemAt(index).widget()
        try:
            window.show()
            app.processEvents()
            first = card(0)
            first.comment_button.click()
            panel = window._inline_panels["feed", "4"]
            window.toggle_saved("3")
            self.assertIs(first, card(0))
            self.assertIs(panel, card(1))
            self.assertEqual(card(2).save_button.text(), "已收藏")
            self.assertEqual(self.db.saved_count(), 1)
            window.navigate(1)
            self.assertEqual(window.saved_layout.itemAt(0).widget().property("articleId"), "3")
            window.navigate(0)
            window.toggle_read("4")
            self.assertEqual(card(0).property("articleId"), "4")
            self.assertIn("已读", card(0).accessibleDescription())
            self.assertIn("收起评论", card(0).comment_button.accessibleName())
            window.delete_article("4")
            self.assertNotIn(("feed", "4"), window._inline_panels)
            window.undo_last_delete()
            self.assertIs(window._inline_panels["feed", "4"], card(1))
        finally:
            window.timer.stop()
            window.tray.hide()
            window.hide()
            window.deleteLater()
            app.processEvents()
