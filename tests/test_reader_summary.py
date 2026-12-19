"""The reader always exposes article content separately from recommendation text."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from unittest.mock import Mock

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from zhigeng.reader_view import ArticleReaderDialog


class ReaderSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.item = {"id":"reader-article", "title":"开发者预览版开放 Siri 应用集成", "source_name":"测试来源", "reason":"涉及 AI，可按当前需要了解。", "summary":"", "content_scope":"title_only"}
        self.dialog = ArticleReaderDialog(self.item, Mock())

    def tearDown(self):
        self.dialog.close()
        self.dialog.deleteLater()
        self.app.processEvents()

    def test_recommendation_cannot_mask_missing_article(self):
        text = self.dialog.browser.toPlainText()
        self.assertIn("标题速览", text)
        self.assertIn(self.item["title"], text)
        self.assertNotIn(self.item["reason"], text)
        self.assertFalse(self.dialog.summary_status.isHidden())
        self.assertFalse(self.dialog.summary_button.isHidden())
        self.assertTrue(self.dialog.summary_button.isEnabled())

    def test_placeholder_summary_is_not_content(self):
        self.dialog.show_content(dict(self.item, summary="点击查看原文。"))
        self.assertIn("标题速览", self.dialog.browser.toPlainText())
        self.assertNotIn("点击查看原文", self.dialog.browser.toPlainText())
        self.assertFalse(self.dialog.summary_button.isHidden())

    def test_update_replaces_fallback_and_does_not_duplicate_document(self):
        item = dict(self.item, article_summary="第一段：开发者可测试应用集成。测试材料列出了支持的设备、系统版本和配置方法，开发者按这些步骤可完成应用连接并查看调用结果。", article_content="第一段：开发者可测试应用集成，使用本地测试工程验证设备连接和调用结果。\n第二段：本文提供已公布的测试范围，以及应用需要配置的权限和接口名称。")
        self.dialog.show_loading()
        self.assertFalse(self.dialog.summary_button.isEnabled())
        self.assertIn("正在读取正文", self.dialog.summary_status.text())
        for _ in range(2):
            self.assertTrue(self.dialog.show_content(item))
        text = self.dialog.browser.toPlainText()
        self.assertNotIn("标题速览", text)
        self.assertEqual(text, item["article_content"])
        self.assertEqual(text.count("来源正文"), 0)
        self.assertTrue(self.dialog.summary_status.isHidden())
        self.assertTrue(self.dialog.summary_button.isHidden())
        self.assertFalse(self.dialog.source_action.isVisible())
        self.dialog.show_content(item)
        self.assertFalse(self.dialog._source_expanded)
        self.assertEqual(self.dialog.browser.toPlainText(), item["article_content"])

    def test_preferred_ai_summary_and_stored_body_remain_readable(self):
        item = dict(self.item, summary="旧的订阅摘要", article_summary="本地正文摘读", ai_summary="AI 生成的有效概述：开发者可在测试系统中配置应用入口，按照公布的接口声明调用能力，并使用演示工程检查设备支持范围与返回结果。", article_content="已保存的公开文章全文。这里包含测试系统的适用范围、应用配置方法和接口声明示例，供开发者完成本地集成并复查返回结果。")
        item["article_content"] *= 22
        item["ai_summary"] += "开发者可以在应用端逐项确认设备型号、接口声明和授权范围。用户发出指令后，系统会将任务送到对应入口，测试人员可用示例工程检查调用结果。"
        self.dialog.show_content(item)
        text = self.dialog.browser.toPlainText()
        self.assertIn("本篇简报", text)
        self.assertIn("AI 生成的有效概述", text)
        self.assertNotIn("已保存的公开文章全文", text)
        self.assertNotIn("旧的订阅摘要", text)
        self.assertNotIn("本地正文摘读", text)
        self.assertEqual(self.dialog.summary_button.text(), "重新整理")
        self.dialog.source_button.click()
        self.assertIn("已保存的公开文章全文", self.dialog.browser.toPlainText())
        self.assertNotIn("AI 生成的有效概述", self.dialog.browser.toPlainText())
        self.dialog.source_button.click()
        self.assertNotIn("已保存的公开文章全文", self.dialog.browser.toPlainText())

    def test_stored_body_without_summary_has_readable_excerpt(self):
        body = "文章中真实的一段材料。" * 120
        self.dialog.show_content(dict(self.item, article_content=body))
        text = self.dialog.browser.toPlainText()
        self.assertIn("正文摘录", text)
        self.assertNotIn("来源正文", text)
        self.assertNotIn(body, text)
        self.assertFalse(self.dialog.summary_button.isHidden())
        self.assertEqual(self.dialog.summary_button.text(), "AI 整理")
        self.dialog.source_button.click()
        self.assertIn(body, self.dialog.browser.toPlainText())

    def test_error_keeps_content_and_offers_retry_signal(self):
        callback = Mock()
        self.dialog.summary_requested.connect(callback)
        self.dialog.show_content(dict(self.item, article_summary="已有的一段可读摘要。"))
        before = self.dialog.browser.toPlainText()
        self.dialog.show_loading()
        self.dialog.show_content_error("网络暂不可用")
        self.assertEqual(self.dialog.browser.toPlainText(), before)
        self.assertEqual(self.dialog.summary_button.text(), "重新获取摘要")
        self.assertTrue(self.dialog.summary_button.isEnabled())
        self.dialog.summary_button.click()
        callback.assert_called_once()

    def test_other_article_cannot_replace_current_document(self):
        before = self.dialog.browser.toPlainText()
        self.assertFalse(self.dialog.show_content(dict(self.item, id="another", article_summary="另一篇摘要")))
        self.assertEqual(self.dialog.browser.toPlainText(), before)

    def test_markup_is_removed_and_unsafe_citation_is_not_linked(self):
        literal = '<img src="https://example.org/pixel"><script>doSomething()</script>'
        facts = "开发者预览提供新的应用接口，测试工程可以核对设备连接情况和调用返回结果，文档列出了支持的版本、权限配置及示例代码。"
        self.dialog.show_content(dict(self.item, article_summary=literal + facts, verification={"citations":[{"title":"坏链接", "url":"javascript:alert(1)"}]}))
        document = self.dialog.browser.document()
        self.assertNotIn(literal, document.toPlainText())
        self.assertNotIn("doSomething", document.toPlainText())
        self.assertIn(facts, document.toPlainText())
        self.assertNotIn("坏链接", document.toPlainText())
        for index in range(document.characterCount()):
            cursor = QTextCursor(document)
            cursor.setPosition(index)
            self.assertFalse(cursor.charFormat().isImageFormat())


if __name__ == "__main__":
    unittest.main()
