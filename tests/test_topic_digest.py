import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta

from zhigeng import ai, topic_digest as topic
from zhigeng.engine import Engine
from zhigeng.sources import build_item
from zhigeng.store import Store, now_iso, SHANGHAI
from brief_fixture_v026 import LONG_BRIEF

SOURCE = {"id": 1, "name": "测试来源", "url": "https://example.org/feed", "kind": "rss", "category": "时事", "enabled": True}
IMPACT = dict(event=1, event_reason="开源代码增加了实验素材，但现有项目尚未依赖该模型。",
              reading=3, reading_reason="运行环境清单可用于预估复现实验所需的设备。")
APPRAISAL = ("1. 【代码让复查有了入口】开放代码和评估方法，让开发者能够逐步复查实验过程。"
             "\n\n2. 【环境清单方便选择设备】运行环境被列出，准备复现实验的人可以先对照自己的设备。"
             "\n\n3. 【参数规模给资源预算线索】文中的参数量提供规模信息，便于理解实验配置。"
             "\n\n4. 【公开数据连接实验记录】具体测试结果被保存下来，后续对照可以使用同一份记录。"
             "\n\n5. 【评估方法是比较的共同语言】说明评价方式，让不同运行结果有可交流的参照。")


def article(n=1, **patches):
    row = build_item(SOURCE, f"人工智能开源模型公布实验数据 {n}", f"https://example.org/story/{n}",
                     "该团队公布了模型的实验数据及开源代码，涵盖运行环境、参数量和评估方法。开发者可以复现实验并查看具体结果。" * 4,
                     now_iso(), "测试作者")
    return dict(row, **patches)


def curated(items, profile, model, key, provider):
    return [{"id": row["id"], "summary": LONG_BRIEF, "appraisal": APPRAISAL, "impact": IMPACT}
            for row in items], {"total_tokens": 120}


def selection_response(endpoint, body, key, provider):
    supplied = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
    items = [{"id": row["id"], "reason": "报道涉及人工智能开源模型的实验结果。"}
             for row in supplied["candidates"][:supplied["max_items"]]]
    content = json.dumps({"items": items}, ensure_ascii=False)
    if provider == "deepseek":
        return {"choices": [{"finish_reason": "stop", "message": {"content": content}}], "usage": {"total_tokens": 60}}
    return {"status": "completed", "output": [{"content": [{"type": "output_text", "text": content}]}], "usage": {"total_tokens": 60}}


class TopicDigestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.engine = Engine(self.store)
        for source in self.store.list_sources():
            self.store.delete_source(source["id"])
        self.store.upsert_source({key: value for key, value in SOURCE.items() if key != "id"})
        for name, kwargs in [
            ("zhigeng.credentials.get_secret", {"return_value": "test-not-a-key"}),
            ("zhigeng.topic_digest.fetch_source", {"return_value": [article()]}),
            ("zhigeng.topic_digest.search_topic", {"return_value": []}),
            ("zhigeng.ai._request_json", {"side_effect": selection_response}),
            ("zhigeng.ai.curate", {"side_effect": curated}),
            ("zhigeng.engine.Engine._enrich_commentary", {"return_value": 0}),
            ("zhigeng.topic_digest.fetch_article_content", {"side_effect": AssertionError("Unexpected network")}),
        ]:
            handle = patch(name, **kwargs)
            handle.start()
            self.addCleanup(handle.stop)

    def test_topic_success_preserves_history_settings_and_flags_with_new_snapshots(self):
        old = article()
        self.store.put_items([old])
        self.store.set_item_flags(old["id"], read=True, saved=True, feedback="useful")
        self.store.update_item_ai(old["id"], "旧期独立详细摘要", "时事", appraisal="旧评议")
        previous = {"id": "old-issue", "title": "旧期", "created_at": now_iso(), "item_ids": [old["id"]], "status": "ready"}
        self.store.save_digest(previous)
        before = self.store.get_item(old["id"])
        settings = self.store.get_settings()
        result = self.engine.generate_topic_digest("人工智能开源模型", max_items=1)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(len(result["item_ids"]), 1)
        new = self.store.get_item(result["item_ids"][0])
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(new["source_article_id"], old["id"])
        self.assertEqual(new["url"], old["url"])
        self.assertEqual(new["ai_summary"], old["summary"])
        self.assertEqual(new["ai_impact"], IMPACT)
        self.assertTrue(new["ai_appraisal"] and new["topic_reason"])
        self.assertNotIn("ai_quality", new)
        self.assertNotIn("ai_attention", new)
        self.assertEqual(result["ai_comments_ready"], 1)
        self.assertEqual(result["ai_comments_failed"], 0)
        self.assertEqual(self.store.get_item(old["id"]), before)
        self.assertEqual(self.store.get_digest("old-issue"), previous)
        self.assertEqual(self.store.get_settings(), settings)
        self.assertEqual(len(self.store.list_digests()), 2)

    def test_deepseek_uses_selected_model_and_temporary_topic_profile(self):
        self.store.save_settings({"ai_provider": "deepseek", "deepseek_model": "deepseek-chat", "profile": "只看古典音乐", "ai_enabled": False})
        with patch("zhigeng.ai._request_json", side_effect=selection_response) as selection, \
                patch("zhigeng.ai.curate", side_effect=curated) as model:
            result = self.engine.generate_topic_digest("人工智能", max_items=1)
        self.assertEqual(result["status"], "ready")
        selection.assert_called_once()
        messages = selection.call_args.args[1]["messages"]
        self.assertNotIn("古典音乐", json.dumps(messages, ensure_ascii=False))
        candidates = json.loads(messages[-1]["content"])
        self.assertEqual(candidates["topic"], "人工智能")
        model.assert_called_once()
        self.assertEqual(model.call_args.args[0][0]["id"], candidates["candidates"][0]["id"])
        self.assertEqual(model.call_args.kwargs["provider"], "deepseek")
        self.assertEqual(model.call_args.args[2], "deepseek-chat")
        self.assertIn("人工智能", model.call_args.args[1])
        self.assertIn("只看古典音乐", model.call_args.args[1])
        self.assertEqual(self.store.stats()["ai_calls_today"], 2)
        self.assertFalse(self.store.get_settings()["ai_enabled"])
        self.assertEqual(self.store.get_settings()["profile"], "只看古典音乐")

    def test_missing_key_does_not_fetch_or_save(self):
        with patch("zhigeng.credentials.get_secret", return_value=""), patch("zhigeng.topic_digest.fetch_source") as fetch:
            result = self.engine.generate_topic_digest("人工智能")
        self.assertEqual(result["status"], "failed")
        self.assertIn("API Key", result["message"])
        self.assertFalse(result["id"])
        fetch.assert_not_called()
        self.assertEqual(self.store.list_digests(), [])

    def test_empty_semantic_selection_does_not_make_general_news_digest(self):
        with patch("zhigeng.topic_digest.select_topic", return_value=[]), patch("zhigeng.ai.curate") as curate:
            result = self.engine.generate_topic_digest("昆曲")
        self.assertEqual(result["status"], "failed")
        self.assertIn("直接相关", result["message"])
        curate.assert_not_called()
        self.assertEqual(self.store.list_digests(), [])
        self.assertEqual(self.store.all_items(), [])

    def test_api_failure_keeps_old_item_and_never_saves_partial_ai(self):
        self.store.put_items([article()])
        before = self.store.all_items()
        with patch("zhigeng.ai.curate", side_effect=ai.AIError("provider timeout")):
            result = self.engine.generate_topic_digest("人工智能")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.store.all_items(), before)
        self.assertEqual(self.store.list_digests(), [])
        with self.store._db() as db:
            statuses = [row[0] for row in db.execute("SELECT status FROM ai_calls")]
        self.assertEqual(statuses, ["completed", "failed_or_unknown"])

    def test_short_ai_output_cannot_publish_topic_issue(self):
        def too_short(*args, **kwargs):
            rows, usage = curated(*args, **kwargs)
            rows[0]["summary"] = "模型实验与代码已经公开，包含运行环境、参数量和评估方法。开发者可以据此复现实验。"
            return rows, usage
        long_report = article(source_content=article()["summary"] * 10, content_scope="source_full_text")
        with patch("zhigeng.topic_digest.fetch_source", return_value=[long_report]), patch("zhigeng.ai.curate", side_effect=too_short):
            result = self.engine.generate_topic_digest("人工智能", max_items=1)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(self.store.list_digests())

    def test_short_material_is_not_inflated(self):
        with patch("zhigeng.topic_digest.fetch_source", return_value=[article(summary="点击查看原文")]):
            result = self.engine.generate_topic_digest("人工智能")
        self.assertEqual(result["status"], "failed")
        self.assertIn("正文和摘要不足", result["message"])
        self.assertEqual(self.store.list_digests(), [])

    def test_fewer_relevant_reports_are_not_padded(self):
        result = self.engine.generate_topic_digest("人工智能", max_items=5)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["item_ids"]), 1)
        self.assertIn("未凑满 5 条", result["message"])

    def test_age_blocklist_retired_and_dismissed_are_excluded(self):
        now = datetime.now(SHANGHAI)
        rows = [article(1), article(2, published_at=(now-timedelta(days=91)).isoformat()),
                article(3, published_at=(now+timedelta(days=1)).isoformat()),
                article(4, url="https://www.zhihu.com/question/1/answer/2"),
                article(5, source_kind="zhihu_author"), article(6, title="屏蔽主题"),
                article(7, author="屏蔽作者"), article(8, dismissed=True)]
        self.store.save_settings({"blocked_terms": ["屏蔽主题"], "blocked_authors": ["屏蔽作者"]})
        with patch("zhigeng.topic_digest.fetch_source", return_value=rows):
            candidates, *_ = topic.collect_candidates(self.store, "人工智能", self.store.get_settings(), lambda _: None)
        self.assertEqual([row["source_article_id"] for row in candidates], [rows[0]["id"]])

    def test_invalid_model_selection_id_or_duplicate_is_rejected(self):
        candidates = [article()]
        payloads = [{"items": [{"id": "invented", "reason": "相关"}]},
                    {"items": [{"id": candidates[0]["id"], "reason": "相关"}] * 2}]
        for payload in payloads:
            def complete(*args):
                return args[-1](payload)
            with patch("zhigeng.topic_digest.DiscussionService._complete", side_effect=complete), self.assertRaises(ai.AIError):
                topic.select_topic(self.store, self.store.get_settings(), "主题", candidates, 3)

    def test_commit_rolls_back_items_if_digest_insert_fails(self):
        existing = {"id": "same-id", "created_at": now_iso(), "item_ids": []}
        self.store.save_digest(existing)
        with self.assertRaises(Exception):
            topic._commit(self.store, existing, [article()])
        self.assertEqual(self.store.all_items(), [])
        self.assertEqual(self.store.get_digest("same-id"), existing)

    def test_lock_released_after_invalid_topic_and_prevents_overlap(self):
        with self.assertRaises(ValueError):
            self.engine.generate_topic_digest("")
        self.assertTrue(self.engine._lock.acquire(False))
        try:
            with self.assertRaises(RuntimeError):
                self.engine.generate_topic_digest("人工智能")
        finally:
            self.engine._lock.release()

    def test_search_uses_public_endpoint_unwraps_publisher_and_excludes_zhihu(self):
        from urllib.parse import quote
        xml = ('<rss><channel><item><title>AI模型开放</title><link>https://www.bing.com/news/apiclick.aspx?url='
               + quote('https://news.example.org/ai') + '</link><description>开发者发布模型及开源代码</description></item>'
               '<item><title>知乎回答</title><link>https://www.zhihu.com/question/1</link></item></channel></rss>').encode()
        # Stop the setUp mock so this test exercises the real search adapter.
        # Obtain original function without reloading shared module globals.
        real_search = self._real_search
        with patch("zhigeng.topic_digest.fetch_bytes", return_value=xml) as fetch:
            rows = real_search("AI")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "https://news.example.org/ai")
        self.assertTrue(fetch.call_args.args[0].startswith("https://www.bing.com/news/search?"))
        self.assertIn("news.example.org", rows[0]["source_name"])

    _real_search = staticmethod(topic.search_topic)


if __name__ == "__main__":
    unittest.main()
