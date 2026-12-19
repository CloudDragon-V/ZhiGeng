"""Legacy material stays accessible without masking concrete brief summaries."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtTest import QTest
from zhigeng.store import Store
from zhigeng.engine import Engine
from zhigeng.ui import MainWindow
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.compact_card import CompactBriefCard
from zhigeng.paper_theme import TypesetLabel
from zhigeng.brief_presentation import display_summary

BODY = "本地测试公告列出了应用支持的系统版本、配置步骤和公开接口。开发者可以使用演示工程连接设备，查看返回结果，再根据对应错误码调整权限设置。"


class PendingContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zhigeng-pending-")
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"schedule_enabled": False, "autostart": False, "ai_enabled": False})
        base = {"summary": BODY, "source_name": "测试来源", "category": "时事", "url": "", "source_id": 1,
                "fetched_at": "2026-11-30T08:00:00+08:00", "published_at": "2026-11-30T08:00:00+08:00"}
        self.rows = [dict(base, id="valid-a", title="应用集成配置已公布", ai_summary="涉及AI，建议阅读。"),
                     dict(base, id="valid-b", title="测试工程增加设备支持"),
                     dict(base, id="roundup", title="甲公司公布新产品；乙地区开放新场馆；丙游戏宣布回归计划", ai_summary="混合新闻的旧AI摘要", ai_appraisal="旧的合集点评"),
                     dict(base, id="empty", title="只知道标题的消息", summary="点击查看原文")]
        self.store.put_items(self.rows)
        self.store.save_digest({"id": "issues", "item_ids": [row["id"] for row in self.rows], "status": "ready", "created_at": "2026-11-30T08:00:00+08:00", "slot_key": ""})
        self.keys = patch("zhigeng.ui.get_secret", return_value="")
        self.keys.start()
        self.window = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.window._allow_system_changes = False
        self.extra = []

    def tearDown(self):
        for w in self.extra:
            w.close()
            w.deleteLater()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        QTest.qWait(30)
        self.keys.stop()
        self.temp.cleanup()

    def cards(self):
        return [self.window.feed_layout.itemAt(i).widget() for i in range(self.window.feed_layout.count())
                if self.window.feed_layout.itemAt(i).widget() and self.window.feed_layout.itemAt(i).widget().property("articleId")]

    def test_quality_filter_applies_before_shuffle_and_pagination_without_deletion(self):
        before = [self.store.get_item(row["id"]) for row in self.rows]
        expected = {"valid-a", "valid-b"}
        self.assertEqual(self.store.count_brief_items(content_only=True), 2)
        pages = [self.store.list_brief_items(limit=1, offset=i, shuffle_seed="fixed", content_only=True) for i in range(2)]
        self.assertEqual({rows[0]["id"] for rows in pages}, expected)
        self.assertEqual(self.store.count_brief_items(), 4)
        self.assertEqual([self.store.get_item(row["id"]) for row in self.rows], before)

    def test_pending_toggle_exposes_history_without_network(self):
        self.assertEqual({c.property("articleId") for c in self.cards()}, {"valid-a", "valid-b"})
        self.assertIn("2 条待补全", self.window.feed_meta.text())
        with patch.object(self.window.engine, "refresh") as network:
            self.window.show_pending_content.setChecked(True)
            self.app.processEvents()
            self.assertEqual(len(self.cards()), 4)
            self.window.show_pending_content.setChecked(False)
            self.assertEqual(len(self.cards()), 2)
            network.assert_not_called()

    def test_stale_ai_placeholder_falls_back_to_concrete_source_in_all_views(self):
        row = self.rows[0]
        self.assertEqual(display_summary(row), BODY)
        compact = CompactBriefCard(row, Mock(), lambda _: "")
        card = self.window.article_card(row)
        reader = ArticleReaderDialog(row, Mock())
        self.extra.extend([compact, card, reader])
        self.assertEqual(compact.summary, BODY)
        self.assertTrue(any(BODY in label.text() for label in card.findChildren(TypesetLabel)))
        text = reader.browser.toPlainText()
        self.assertIn(BODY, text)
        self.assertNotIn("涉及AI，建议阅读", text)

    def test_legacy_roundup_reader_keeps_original_material_without_old_mixed_ai(self):
        reader = ArticleReaderDialog(self.rows[2], Mock())
        self.extra.append(reader)
        text = reader.browser.toPlainText()
        self.assertIn("合集原始材料", text)
        self.assertIn(BODY, text)
        self.assertNotIn("混合新闻的旧AI摘要", text)
        self.assertNotIn("旧的合集点评", text)
        self.assertFalse(reader.summary_status.isHidden())


if __name__ == "__main__":
    unittest.main()
