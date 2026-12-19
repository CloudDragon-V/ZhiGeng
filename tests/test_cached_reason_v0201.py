"""Legacy recommendation fields stay stored but never appear in reading or AI context."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel
from zhigeng import ai, credentials
from zhigeng.compact_card import CompactBriefCard
from zhigeng.engine import Engine
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.inline_comments import InlineCommentsPanel
from zhigeng.store import Store
from zhigeng.ui import MainWindow

BAD_REASON = "一个日常购物产品案例：提速靠提前算好可复用的结果，而不是让模型回答得更快。"
GOOD_REASON = "一个日常购物产品案例：提速靠提前算好可复用的结果。"
SOURCE = "材料说明：该服务先计算购物建议，用户提出请求时再调用缓存结果。这是来源所描述的技术安排，而不是对所有模型速度的测量。"


class CachedReasonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def fixture(self, **changes):
        return dict(id="758140072abf228e859382d6", title="DoorDash 购物产品测试材料", source_name="测试来源",
                    summary=SOURCE, article_summary=SOURCE, ai_summary=SOURCE, article_content=SOURCE * 2,
                    ai_appraisal=None, ai_reason=BAD_REASON, category="时事", content_scope="source_summary",
                    fetched_at="2026-12-01T08:00:00+08:00", published_at="2026-12-01T08:00:00+08:00", **changes)

    def test_reader_hides_legacy_reason_without_rewriting_summary_or_source(self):
        item = self.fixture()
        original = deepcopy(item)
        reader = ArticleReaderDialog(item, lambda url: None)
        try:
            self.assertNotIn("荐读", reader.browser.toPlainText())
            reader.set_comments_expanded(True)
            text = reader.comments_panel.browser.toPlainText()
            self.assertNotIn(GOOD_REASON, text)
            self.assertNotIn(BAD_REASON, text)
            self.assertNotIn("AI 评议 ·", text)
            self.assertIn(SOURCE, reader.browser.toPlainText())  # Actual source/summary comparison remains in the article.
            reader.source_button.click()
            self.assertIn(SOURCE, reader.browser.toPlainText())
            self.assertEqual(item, original)
            self.assertEqual(reader._item, original)
        finally:
            reader.deleteLater()
            self.app.processEvents()

    def test_neither_legacy_reason_field_can_create_a_recommendation_block(self):
        item = self.fixture()
        item.update(ai_reason="这并不意味着所有用户都能受益。", reason="普通本地推荐理由")
        reader = ArticleReaderDialog(item, lambda url: None)
        try:
            reader.set_comments_expanded(True)
            self.assertNotIn("荐读", reader.comments_panel.browser.toPlainText())
            item.update(ai_reason=None, reason=BAD_REASON)
            reader.show_content(item)
            self.assertNotIn(GOOD_REASON, reader.comments_panel.browser.toPlainText())
            self.assertNotIn(BAD_REASON, reader.comments_panel.browser.toPlainText())
        finally:
            reader.deleteLater()
            self.app.processEvents()

    def test_traditional_card_compact_summary_and_secretary_context(self):
        with ExitStack() as isolated, tempfile.TemporaryDirectory(prefix="cached-reason-") as temporary:
            isolated.enter_context(patch("zhigeng.ui.get_secret", return_value=""))
            isolated.enter_context(patch.object(credentials, "get_secret", return_value=""))
            transport = isolated.enter_context(patch.object(ai, "urlopen", side_effect=AssertionError("Live AI blocked")))
            store = Store(Path(temporary))
            store.save_settings({"ai_enabled": False, "autostart": False, "schedule_enabled": False})
            item = self.fixture()
            store.put_items([item])
            window = MainWindow(store, Engine(store), auto_start=False)
            window._allow_system_changes = False
            cards = []
            try:
                card = window.article_card(item)
                cards.append(card)
                labels = [label.text() for label in card.findChildren(QLabel)]
                self.assertFalse(any(GOOD_REASON in text for text in labels))
                self.assertFalse(any(BAD_REASON in text for text in labels))
                inline = InlineCommentsPanel(item, lambda _: None)
                cards.append(inline)
                self.assertNotIn(GOOD_REASON, inline.browser.toPlainText())
                self.assertNotIn(BAD_REASON, inline.browser.toPlainText())
                empty = window.article_card(dict(item, ai_reason="这并不意味着所有用户都能受益。"))
                cards.append(empty)
                self.assertFalse(any(label.text().startswith("推荐理由") for label in empty.findChildren(QLabel)))
                compact = CompactBriefCard(item, lambda: None, lambda value: "")
                cards.append(compact)
                self.assertEqual(compact.summary, SOURCE * 2)
                window._assistant_context_id = item["id"]
                selected = window._assistant_context()["selected_article"]
                self.assertNotIn("ai_reason", selected)
                self.assertNotIn("reason", selected)
                for field in ("summary", "article_summary", "ai_summary", "article_content"):
                    self.assertEqual(selected[field], item[field])
                self.assertEqual(store.get_item(item["id"])["ai_reason"], BAD_REASON)
                transport.assert_not_called()
            finally:
                for card in cards:
                    card.deleteLater()
                window.timer.stop()
                window.tray.hide()
                window.hide()
                window.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
