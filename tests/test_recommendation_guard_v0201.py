"""Retired recommendations consume no generated fields or model context."""
import json
from pathlib import Path
import tempfile
import unittest

from zhigeng import ai
from zhigeng.appraisal import has_complete_appraisal
from zhigeng.discussion import _article_context
from zhigeng.store import Store
from zhigeng.content_quality import source_material
import test_appraisal_style_v014 as fixture


CASE = next(row for row in json.loads((Path(__file__).parent / "fixtures/appraisal_style_v020.json").read_text(encoding="utf-8")) if row["name"] == "live_doorsdash_ai_reason")
BAD = CASE["input"]


class RecommendationRemovalTests(unittest.TestCase):
    def test_curation_accepts_no_reason_and_keeps_summary_and_comments(self):
        base = dict(id="one", summary=fixture.LONG_BRIEF, appraisal=fixture.APPRAISAL,
                    category="时事", attention="值得关注", quality="正常")
        result = ai.validate_result({"items": [base]}, [{"id": "one"}])
        self.assertNotIn("reason", result[0])
        self.assertEqual(result[0]["summary"], fixture.LONG_BRIEF)
        self.assertTrue(has_complete_appraisal(result[0]["appraisal"]))
        self.assertEqual(ai.validate_result({"items": result}, [{"id": "one"}]), result)
        schema = ai.SCHEMA["properties"]["items"]["items"]
        self.assertNotIn("reason", schema["properties"])
        self.assertNotIn("reason", schema["required"])

    def test_refresh_and_topic_finish_without_generating_recommendations(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), fixture.environment(provider) as (store, engine, item, request):
                issue = engine.refresh()
                saved = store.get_item(issue["item_ids"][0])
                self.assertNotIn("ai_reason", saved)
                self.assertEqual(saved["ai_summary"], fixture.LONG_BRIEF)
                self.assertEqual(saved["ai_comments_status"], "ready")
                topic = engine.generate_topic_digest("小麦与城市", max_items=1)
                selected = store.get_item(topic["item_ids"][0])
                self.assertNotIn("ai_reason", selected)
                self.assertTrue(selected["topic_reason"])
                self.assertEqual(selected["ai_summary"], fixture.LONG_BRIEF)
                self.assertEqual(selected["ai_comments_status"], "ready")
                self.assertEqual(request.call_count, 3)
                for call in request.call_args_list:
                    body = call.args[1]
                    instructions = body["messages"][0]["content"] if provider == "deepseek" else body["instructions"]
                    supplied = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
                    if "articles" in supplied:
                        self.assertNotIn('"reason"', instructions)
                        self.assertNotIn("推荐理由", instructions)
                        self.assertNotIn("荐读", instructions)

    def test_old_cached_reasons_remain_stored_but_do_not_enter_model_context(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            item = dict(id="758140072abf228e859382d6", title="DoorDash利用AI智能体将生鲜杂货复购延迟从16秒降至2秒",
                        fetched_at="2026-12-01T12:00:00+08:00", ai_appraisal=None, ai_reason=BAD, reason=BAD, topic_reason=BAD,
                        summary=BAD, ai_summary=BAD, article_summary=BAD, source_content=BAD)
            store.put_items([item])
            before = store.get_item(item["id"])
            context = _article_context(before)
            for key in ("ai_reason", "reason", "topic_reason"):
                self.assertNotIn(key, context)
            self.assertEqual(context["summary"], BAD)
            self.assertEqual(context["brief_summary"], BAD)
            self.assertEqual(store.get_item(item["id"]), before)
            saved = store.update_item_ai(item["id"], BAD, "时事", appraisal=fixture.APPRAISAL)
            for key in ("ai_reason", "reason", "topic_reason", "summary", "ai_summary", "article_summary", "source_content"):
                self.assertEqual(saved[key], BAD)
            self.assertEqual(saved["ai_comments_status"], "ready")
            store.save_appraisal(item["id"], fixture.APPRAISAL)
            restored = Store(Path(directory)).get_item(item["id"])
            self.assertEqual(restored["ai_reason"], BAD)
            self.assertEqual(restored["ai_comments_status"], "ready")


if __name__ == "__main__":
    unittest.main()
