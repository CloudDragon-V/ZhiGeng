"""Editorial routing and persistence: fixtures, never live paid requests."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng import ai
from zhigeng.discussion import _article_context
from zhigeng.engine import Engine, needs_summary_editing
from zhigeng.reading_policy import source_length
from zhigeng.sources import build_item
from zhigeng.store import Store, SHANGHAI, now_iso


TITLE = "游戏工具发布本地制作功能"
SOURCE = {"id": 1, "name": "量子位", "category": "个人发展", "kind": "rss", "url": "https://example.org/feed", "enabled": True}
BODY = "\n\n".join(
    f"第{n}组开发人员在本地编辑器中测试角色制作流程，记录了资源导入、动作修改和导出三个环节。"
    f"本轮测试使用{100 + n}份素材，项目组将运行环境和操作步骤一同公开，方便其他开发者按相同条件复查。"
    f"第{n}组也列出两项启动配置，保存测试截图和处理记录。素材按角色名称分组，导出的文件附带日期和本轮编号。"
    for n in range(1, 9)
)
NOISE = '< img id="wx_img" src="https://example.org/logo.png" width="400" height="400">\n\n' + TITLE + "\n\n闻乐\n\n2026-12-01\n\n08:33:12\n\n来源：量子位\n\n"
EDITED = "项目组公开了本地编辑器中的角色制作测试资料，涵盖资源导入、动作修改和导出。八组测试分别记录了所用素材及运行环境，开发者可按已公布的操作步骤复查相应流程。"


def response(endpoint, body, key, provider):
    supplied = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
    if "candidates" in supplied:
        payload = {"items": [{"id": row["id"], "reason": "涉及游戏制作流程。"} for row in supplied["candidates"][:1]]}
    else:
        payload = {"items": [{"id": row["id"], "summary": NOISE + EDITED, "appraisal": "公布操作步骤之后，其他开发者能够在相同条件下复查流程。",
                              "category": "个人发展", "attention": "知道就好", "quality": "正常"}
                             for row in supplied["articles"]]}
    text = json.dumps(payload, ensure_ascii=False)
    if provider == "deepseek":
        return {"choices": [{"finish_reason": "stop", "message": {"content": text}}], "usage": {"total_tokens": 10}}
    return {"status": "completed", "output": [{"content": [{"type": "output_text", "text": text}]}], "usage": {"total_tokens": 10}}


class EditorialTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.engine = Engine(self.store)
        self.item = build_item(SOURCE, TITLE, "https://example.org/article/1", "全球游戏研究新动向", now_iso(), "闻乐")
        self.item.update(article_content=NOISE + BODY, article_summary=NOISE + BODY[:100], content_scope="source_full_text")
        self.assertGreater(source_length(self.item), 1000)
        self.store.put_items([self.item])
        for name, options in (
            ("zhigeng.credentials.get_secret", {"return_value": "fixture-key"}),
            ("zhigeng.ai._request_json", {"side_effect": response}),
            ("zhigeng.engine.fetch_article_content", {"side_effect": AssertionError("Unexpected fetch")}),
            ("zhigeng.topic_digest.fetch_article_content", {"side_effect": AssertionError("Unexpected fetch")}),
        ):
            handle = patch(name, **options)
            mocked = handle.start()
            self.addCleanup(handle.stop)
            if name.endswith("_request_json"):
                self.request = mocked
            elif name == "zhigeng.engine.fetch_article_content":
                self.fetch = mocked

    def assert_clean(self, value):
        for fragment in ("wx_img", "logo.png", "08:33:12", "来源：量子位", "\n闻乐\n"):
            self.assertNotIn(fragment, value)

    def test_cached_body_without_ai_gets_editorial_pass_for_both_providers(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider):
                self.store.save_settings({"ai_provider": provider, provider + "_model": "fixture-text"})
                calls = self.request.call_count
                result = self.engine.ensure_article_summary(self.item["id"], force=True)
                self.assertEqual(self.request.call_count, calls + 1)
                self.assertTrue(result["summary_edited"])
                self.assertEqual(result["item"]["ai_summary"], EDITED)
                self.assertEqual(result["item"]["summary_edit_version"], 1)
                self.assertEqual(result["item"]["article_content"], NOISE + BODY)
                _, body, _, routed = self.request.call_args.args
                self.assertEqual(routed, provider)
                instructions = body["messages"][0]["content"] if provider == "deepseek" else body["instructions"]
                self.assertEqual(instructions.count(ai.SUMMARY_EDITORIAL_INSTRUCTIONS), 1)
                data = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
                self.assert_clean(data["articles"][0]["summary"])
                self.assertIn("101份素材", data["articles"][0]["summary"])
        self.fetch.assert_not_called()

    def test_reader_first_open_edits_cached_article_then_reuses_it(self):
        self.assertTrue(needs_summary_editing(self.item))
        first = self.engine.ensure_article_summary(self.item["id"])
        second = self.engine.ensure_article_summary(self.item["id"])
        self.assertTrue(first["summary_edited"])
        self.assertTrue(second["cached"])
        self.assertFalse(needs_summary_editing(second["item"]))
        self.assertEqual(self.request.call_count, 1)
        self.fetch.assert_not_called()

    def test_full_eight_thousand_character_article_reaches_editorial_model(self):
        material = "有" * 8213 + "末尾记录了项目的执行条件以及结果。"
        row = ai.prepare_articles([dict(self.item, article_content=material)])[0]
        self.assertEqual(row["summary"], material)
        self.assertFalse(row["source_text_truncated"])
        self.assertEqual(row["content_scope"], "article_full_text")
        long_row = ai.prepare_articles([dict(self.item, article_content="源" * 14000)])[0]
        self.assertEqual(len(long_row["summary"]), 12000)
        self.assertTrue(long_row["source_text_truncated"])
        self.assertEqual(long_row["content_scope"], "source_excerpt")

    def test_force_rewrites_existing_summary_without_changing_flags_or_issue(self):
        self.store.update_item_ai(self.item["id"], "旧稿保留了很多广告和铺垫。" * 6, "时事")
        self.store.set_item_flags(self.item["id"], read=True, saved=True, feedback="useful")
        digest = {"id": "issue", "title": "早报", "created_at": now_iso(), "item_ids": [self.item["id"]], "status": "ready"}
        self.store.save_digest(digest)
        result = self.engine.ensure_article_summary(self.item["id"], force=True)
        self.request.assert_called_once()
        self.assertEqual(result["item"]["ai_summary"], EDITED)
        self.assertTrue(result["item"]["read"] and result["item"]["saved"])
        self.assertEqual(result["item"]["feedback"], "useful")
        self.assertEqual(self.store.get_digest("issue"), digest)
        self.fetch.assert_not_called()

    def test_failure_cooldown_survives_engine_restart_and_manual_retry_overrides(self):
        with patch("zhigeng.ai._request_json", side_effect=ai.AIError("模拟连接失败")) as request:
            first = self.engine.ensure_article_summary(self.item["id"])
            second = Engine(self.store).ensure_article_summary(self.item["id"])
            self.assertEqual(request.call_count, 1)
            self.assertEqual(first["editing_status"], "failed")
            self.assertFalse(first["summary_edited"])
            self.assertTrue(second["cached"])
            self.assertFalse(needs_summary_editing(second["item"]))
            self.engine.ensure_article_summary(self.item["id"], force=True)
            self.assertEqual(request.call_count, 2)
        expired = dict(second["item"], summary_edit_checked_at=(datetime.now(SHANGHAI) - timedelta(minutes=6)).isoformat())
        self.assertTrue(needs_summary_editing(expired))
        local = dict(expired, ai_summary=EDITED, summary_edit_status="local")
        self.assertTrue(needs_summary_editing(local))
        local["summary_edit_checked_at"] = now_iso()
        self.assertFalse(needs_summary_editing(local))

    def test_forced_failure_keeps_old_summary_and_never_reports_old_ready_as_success(self):
        self.store.update_item_ai(self.item["id"], EDITED, "时事", edited=True)
        with patch("zhigeng.ai._request_json", side_effect=ai.AIError("模拟失败")):
            result = self.engine.ensure_article_summary(self.item["id"], force=True)
        self.assertEqual(result["item"]["ai_summary"], EDITED)
        self.assertFalse(result["summary_edited"])
        self.assertEqual(result["status"], "partial")
        self.assertIn("重新整理未完成", result["message"])

    def test_rejected_copy_keeps_prior_editorial_summary_and_its_label(self):
        self.store.update_item_ai(self.item["id"], EDITED, "时事", edited=True)
        copied = {"id": self.item["id"], "summary": "\n\n".join(BODY.split("\n\n")[:3]), "category": "个人发展", "attention": "知道就好", "quality": "正常"}
        with patch("zhigeng.ai.curate", return_value=([copied], None)):
            result = self.engine.ensure_article_summary(self.item["id"], force=True)
        self.assertFalse(result["summary_edited"])
        self.assertEqual(result["item"]["ai_summary"], EDITED)
        self.assertEqual(result["item"]["summary_edit_status"], "failed")
        self.assertFalse(needs_summary_editing(result["item"]))

    def test_source_change_during_model_call_rejects_result(self):
        def changed(*args):
            self.store.update_article_content(self.item["id"], {"article_content": "项目组更正了测试材料。" * 30})
            return response(*args)
        with patch("zhigeng.ai._request_json", side_effect=changed):
            result = self.engine.ensure_article_summary(self.item["id"], force=True)
        self.assertFalse(result["summary_edited"])
        self.assertNotIn("ai_summary", result["item"])
        self.assertIn("原文已变更", result["message"])

    def test_long_verbatim_output_is_a_local_extract_not_claimed_as_edited(self):
        summary, edited = ai.edited_summary("\n\n".join(BODY.split("\n\n")[:3]), self.item)
        self.assertFalse(edited)
        self.assert_clean(summary)
        self.assertIn("101份素材", summary)
        short = dict(self.item, article_content=EDITED)
        self.assertEqual(ai.edited_summary(EDITED, short), (EDITED, True))

    def test_discussion_context_cleans_legacy_material_before_truncation(self):
        context = _article_context(dict(self.item, summary=NOISE + EDITED, ai_summary=NOISE + EDITED))
        self.assert_clean(context["source_text"])
        self.assertEqual(context["brief_summary"], EDITED)
        self.assertIn("108份素材", context["source_text"])

    def test_topic_uses_same_editorial_adapter_and_stamps_new_snapshot_only(self):
        before = self.store.get_item(self.item["id"])
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), patch("zhigeng.topic_digest.collect_candidates", return_value=([self.item], [], 1, 1)), patch.object(self.engine, "_enrich_commentary", return_value=0):
                self.store.save_settings({"ai_provider": provider, provider + "_model": "fixture-text"})
                calls = self.request.call_count
                result = self.engine.generate_topic_digest("游戏制作", max_items=1)
                self.assertEqual(self.request.call_count, calls + 2)
                self.assertEqual(len(result["item_ids"]), 1)
                snapshot = self.store.get_item(result["item_ids"][0])
                self.assertEqual(snapshot["ai_summary"], EDITED)
                self.assertEqual(snapshot["summary_edit_version"], 1)
                self.assertEqual(snapshot["summary_edit_status"], "ready")
                self.assertEqual(self.store.get_item(self.item["id"]), before)


if __name__ == "__main__":
    unittest.main()
