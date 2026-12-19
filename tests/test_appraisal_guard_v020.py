"""Real model-result, storage and cached-widget regressions; no paid calls."""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFrame, QLabel
from PySide6.QtTest import QTest
from zhigeng import ai, credentials
from zhigeng.appraisal import clean_appraisal, split_appraisal, appraisal_style_issues
from zhigeng.discussion import DiscussionService, _article_context
from zhigeng.assistant_panel import _safe_panel_error as _safe_error
from zhigeng.engine import Engine
from zhigeng.paper_theme import TypesetLabel
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.inline_comments import InlineCommentsPanel
from zhigeng.store import Store
from zhigeng.content_quality import source_material
from zhigeng.ui import MainWindow
import test_appraisal_style_v014 as route_fixture


CASES = json.loads((Path(__file__).parent / "fixtures/appraisal_style_v020.json").read_text(encoding="utf-8"))
BAD = CASES[0]["input"]
GOOD = CASES[0]["expected"]
ONLY_BAD = "这并不意味着成本已经下降。"


class LocalAppraisalGuardTests(unittest.TestCase):
    def test_cross_platform_cases_are_clean_and_idempotent(self):
        for case in CASES:
            with self.subTest(case=case["name"]):
                result = clean_appraisal(case["input"])
                self.assertEqual(result, case["expected"])
                self.assertEqual(clean_appraisal(result), result)
                self.assertEqual(appraisal_style_issues(result), [])

    def test_sentence_inside_quote_is_not_promoted_or_left_with_broken_quotes(self):
        value = '作者说“缓存可以提前算。它不是加速模型，而是减少重复计算。”。正常的独立观察保留。'
        self.assertEqual(clean_appraisal(value), "正常的独立观察保留。")

    def test_more_corrective_variants_never_flip_their_claim(self):
        for prefix in ("并不说明", "并不表示", "不等同于", "未必意味着", "不一定代表", "绝非"):
            with self.subTest(prefix=prefix):
                value = "这" + prefix + "服务已经恢复。机器仍然不能启动。"
                self.assertEqual(clean_appraisal(value), "机器仍然不能启动。")

    def test_one_remaining_opinion_loses_stale_number_and_keeps_negative_facts(self):
        value = "1. 这不代表问题已解决。\n\n2. 机器仍不支持旧插件。"
        self.assertEqual(split_appraisal(value), ["机器仍不支持旧插件。"])

    def test_both_providers_refresh_topic_and_regenerate_use_the_same_gate(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), route_fixture.environment(provider) as (store, engine, item, request), patch.object(route_fixture, "APPRAISAL", BAD):
                result = engine.refresh()
                saved = store.get_item(result["item_ids"][0])
                self.assertEqual(saved["ai_appraisal"], GOOD)
                self.assertEqual(saved["ai_summary"], source_material(item))
                topic = engine.generate_topic_digest("小麦与城市", max_items=1)
                self.assertEqual(store.get_item(topic["item_ids"][0])["ai_appraisal"], GOOD)
                # Supply five distinct comments while retaining the original
                # style-removal assertion for the user's concrete sentence.
                from test_inline_comments_backend_v022 import COMMENTS
                five = "\n\n".join(f"{index}. {part}" for index, part in enumerate([BAD] + COMMENTS[1:], 1))
                with patch.object(route_fixture, "APPRAISAL", five):
                    comments = split_appraisal(DiscussionService(store).appraise(saved))
                self.assertEqual(len(comments), 5)
                self.assertEqual(comments[0], GOOD)

    def test_bad_appraisal_does_not_throw_away_valid_batch_summary(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), route_fixture.environment(provider) as (store, engine, item, request), patch.object(route_fixture, "APPRAISAL", ONLY_BAD):
                result = engine.refresh()
                saved = store.get_item(result["item_ids"][0])
                self.assertEqual(saved["ai_summary"], source_material(item))
                self.assertEqual(saved["ai_appraisal"], "")
                self.assertEqual(result["status"], "partial")
                self.assertEqual(result["ai_comments_failed"], 1)

    def test_standalone_bad_response_fails_without_overwriting_previous_appraisal(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), route_fixture.environment(provider) as (store, engine, item, request), patch.object(route_fixture, "APPRAISAL", ONLY_BAD):
                store.put_items([dict(item, ai_appraisal="保留原来的具体评议。")])
                before = store.get_item(item["id"])
                with self.assertRaisesRegex(ai.AIError, "未采用") as caught:
                    DiscussionService(store).appraise(before)
                self.assertIn("未采用", _safe_error(caught.exception))
                self.assertEqual(store.get_item(item["id"]), before)
                with store._db() as db:
                    self.assertEqual(db.execute("SELECT status FROM ai_calls").fetchall(), [("failed_or_unknown",)])

    def test_storage_writes_gate_only_appraisal_and_old_cache_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            item = dict(id="cache", title="缓存保留", summary=ONLY_BAD, source_content=BAD, ai_appraisal=BAD, fetched_at="2026-12-01T12:00:00+08:00")
            store.put_items([item])
            before = store.get_item("cache")
            self.assertEqual(clean_appraisal(before["ai_appraisal"]), GOOD)
            self.assertEqual(store.get_item("cache"), before)
            store.update_item_ai("cache", ONLY_BAD, "时事", appraisal=BAD)
            saved = store.get_item("cache")
            self.assertEqual(saved["ai_appraisal"], GOOD)
            self.assertEqual(saved["ai_summary"], ONLY_BAD)
            self.assertEqual(saved["source_content"], BAD)
            with self.assertRaisesRegex(ValueError, "没有可采用"):
                store.save_appraisal("cache", ONLY_BAD)
            self.assertEqual(store.get_item("cache"), saved)

    def test_discussion_context_does_not_seed_model_with_old_bad_appraisal(self):
        value = _article_context(dict(title="购物案例", summary=ONLY_BAD, ai_appraisal=BAD))
        self.assertEqual(value["ai_appraisal"], GOOD)
        self.assertEqual(value["summary"], ONLY_BAD)


class CachedAppraisalDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_raw_single_cached_opinion_is_filtered_in_card_reader_and_assistant(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(credentials, "PREFIX", "ZhiGeng-QA/guard-" + uuid.uuid4().hex + "/"), patch("zhigeng.ui.get_secret", return_value=""), patch.object(ai, "urlopen", side_effect=AssertionError("No live model calls")) as transport:
            store = Store(Path(directory))
            store.save_settings({"ai_enabled": False, "autostart": False, "schedule_enabled": False})
            item = dict(id="old-cache", title="产品预计算结果", summary="产品把可以重复使用的计算结果预先算好，收到请求时调用已经保存的结果。这种做法减少了同一批数据被重复计算的次数。" * 3,
                        ai_appraisal=BAD, source_name="本地测试", category="科技与科学", fetched_at="2026-12-01T12:00:00+08:00")
            store.put_items([item])
            original = store.get_item(item["id"])
            window = MainWindow(store, Engine(store), auto_start=False)
            window._allow_system_changes = False
            created = []
            try:
                for appraisal in (BAD, ONLY_BAD):
                    row = dict(original, ai_appraisal=appraisal)
                    card = window.article_card(row)
                    reader = ArticleReaderDialog(row, lambda _: None)
                    inline = InlineCommentsPanel(row, lambda _: None)
                    created.extend((card, reader, inline))
                    self.assertNotIn("AI 评议", reader.browser.toPlainText())
                    self.assertIsNone(card.findChild(QFrame, "articleOpinion"))
                    reader.set_comments_expanded(True)
                    rendered = reader.comments_panel.browser.toPlainText()
                    self.assertNotIn("而不是", rendered)
                    self.assertNotIn("并不意味着", rendered)
                    if appraisal == BAD:
                        self.assertIn(GOOD, rendered)
                        self.assertIn(GOOD, inline.browser.toPlainText())
                    else:
                        self.assertNotIn("AI 评议 ·", rendered)
                        self.assertIsNone(card.findChild(QFrame, "articleOpinion"))
                self.assertEqual(store.get_item(item["id"]), original)
                record = "AI 评议已保存：\n" + BAD
                panel = window.assistant_panel
                for role in ("user", "assistant", "system"):
                    body = panel._append_message(role, record, follow=False)
                    self.assertEqual(body.text(), "AI 评议已保存：\n" + GOOD if role == "system" else record)
                self.assertEqual(panel._append_message("system", BAD, follow=False).text(), BAD)
                transport.assert_not_called()
            finally:
                for widget in created:
                    widget.hide()
                    widget.deleteLater()
                window.timer.stop()
                window.tray.hide()
                window.deleteLater()
                QTest.qWait(30)
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
