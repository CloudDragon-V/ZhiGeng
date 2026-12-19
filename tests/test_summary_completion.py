"""A brief must keep readable source material across generation and re-fetches."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng.engine import Engine
from zhigeng.store import Store, now_iso
from zhigeng.sources import build_item
from zhigeng.article_content import ArticleContentError
from zhigeng.ai import AIError
from zhigeng.appraisal import distinct_appraisals
from brief_fixture_v026 import LONG_BRIEF
from test_appraisal_style_v014 import APPRAISAL, MATERIAL

SOURCE = {"id": 1, "kind": "rss", "name": "测试新闻", "url": "https://example.org/feed", "category": "时事", "enabled": True}
BODY = MATERIAL * 16


class SummaryCompletionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.engine = Engine(self.store)
        self.key_patch = patch("zhigeng.credentials.get_secret", return_value="")
        self.key_patch.start()
        self.fetch_patch = patch("zhigeng.engine.fetch_article_content", return_value={"text": BODY, "content_scope": "source_full_text", "source_url": "https://example.org/public", "status": "ready"})
        self.fetch = self.fetch_patch.start()

    def tearDown(self):
        self.fetch_patch.stop()
        self.key_patch.stop()
        self.temp.cleanup()

    def article(self, number=1, **updates):
        row = build_item(SOURCE, f"谷物与早期文字记录第{number}篇", f"https://example.org/article/{number}", "", now_iso())
        row.update(updates)
        self.store.put_items([row])
        return row

    def publish(self, ids):
        self.store.save_digest({"id": "history", "title": "历史简报", "created_at": now_iso(), "item_ids": ids, "slot_key": "", "status": "ready"})

    def curate(self, rows, *args, **kwargs):
        return ([{"id": row["id"], "summary": LONG_BRIEF, "appraisal": APPRAISAL,
                  "category": "兴趣探索", "attention": "值得关注", "quality": "正常"} for row in rows], {"tokens": 10})

    def assert_complete(self, item):
        self.assertEqual(item["ai_summary"], LONG_BRIEF)
        self.assertGreaterEqual(len("".join(item["ai_summary"].split())), 1000)
        self.assertEqual(len(distinct_appraisals(item["ai_appraisal"])), 5)
        self.assertEqual(item["ai_comments_status"], "ready")

    def test_reader_fetches_once_then_uses_saved_summary_without_paid_repeat(self):
        row = self.article()
        self.store.set_item_flags(row["id"], read=True, saved=True, feedback="useful")
        with patch("zhigeng.credentials.get_secret", return_value="test-key"), patch("zhigeng.ai.curate", side_effect=self.curate) as ai:
            opened = self.engine.ensure_article_summary(row["id"])
            self.assertEqual(opened["item"]["article_content"], BODY)
            self.assertFalse(opened["ai_attempted"])
            ai.assert_not_called()
            result = self.engine.ensure_article_summary(row["id"], force=True)
            cached = self.engine.ensure_article_summary(row["id"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["item"]["article_content"], BODY)
        self.assertTrue(result["item"]["article_summary"])
        self.assertTrue(result["summary_edited"])
        self.assert_complete(result["item"])
        self.assert_complete(cached["item"])
        self.assertEqual(ai.call_count, 1)
        self.assertEqual(self.fetch.call_count, 1)
        self.assertTrue(cached["cached"])
        for flag in ("read", "saved"):
            self.assertTrue(cached["item"][flag])
        self.assertEqual(cached["item"]["feedback"], "useful")
        self.assertEqual(cached["item"]["title"], row["title"])
        self.assertEqual(cached["item"]["url"], row["url"])

    def test_existing_full_text_gets_local_extract_without_network_or_ai(self):
        row = self.article(source_content=BODY, content_scope="source_full_text")
        with patch("zhigeng.ai.curate") as ai:
            result = self.engine.ensure_article_summary(row["id"])
        self.assertTrue(result["item"]["article_summary"])
        self.fetch.assert_not_called()
        ai.assert_not_called()

    def test_retry_does_not_treat_video_page_metadata_as_a_video_transcript(self):
        row = self.article(platform="bilibili", content_scope="video_description")
        with patch("zhigeng.ai.curate") as ai:
            result = self.engine.ensure_article_summary(row["id"], force=True)
        self.assertEqual(result["status"], "unavailable")
        self.fetch.assert_not_called()
        ai.assert_not_called()

    def test_model_failure_keeps_real_extract_readable(self):
        row = self.article()
        with patch("zhigeng.credentials.get_secret", return_value="test-key"), patch("zhigeng.ai.curate", side_effect=AIError("模拟失败")) as model:
            result = self.engine.ensure_article_summary(row["id"], force=True)
            reopened = self.engine.ensure_article_summary(row["id"])
        model.assert_called_once()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["editing_status"], "failed")
        self.assertEqual(result["item"]["ai_comments_status"], "failed")
        self.assertNotIn("ai_summary", result["item"])
        self.assertTrue(result["item"]["article_summary"])
        self.assertIn(result["item"]["article_summary"], BODY)
        self.assertEqual(reopened["status"], "ready")
        self.assertEqual(reopened["item"]["article_content"], BODY)
        self.assertTrue(reopened["cached"])

    def test_failure_does_not_turn_recommendation_into_summary_and_cools_down(self):
        row = self.article(reason="涉及人工智能，可按当前需要了解。")
        self.fetch.side_effect = ArticleContentError("正文暂时不可用")
        first = self.engine.ensure_article_summary(row["id"])
        second = self.engine.ensure_article_summary(row["id"])
        self.assertEqual(first["status"], "unavailable")
        self.assertEqual(self.fetch.call_count, 1)
        self.assertTrue(second["cached"])
        self.assertFalse(second["item"].get("article_summary"))
        self.engine.ensure_article_summary(row["id"], force=True)
        self.assertEqual(self.fetch.call_count, 2)

    def test_unchanged_rss_does_not_erase_page_material_or_model_summary(self):
        row = self.article()
        with patch("zhigeng.credentials.get_secret", return_value="test-key"), patch("zhigeng.ai.curate", side_effect=self.curate):
            self.engine.ensure_article_summary(row["id"], force=True)
        before = self.store.get_item(row["id"])
        self.assert_complete(before)
        self.store.put_items([dict(row, fetched_at=now_iso())])
        after = self.store.get_item(row["id"])
        for key in ("article_content", "article_summary", "article_content_url", "content_checked_at", "ai_summary", "ai_appraisal", "ai_comments_status"):
            self.assertEqual(after[key], before[key])

    def test_changed_rss_body_invalidates_old_page_and_derived_summary(self):
        row = self.article()
        self.engine.ensure_article_summary(row["id"])
        self.store.update_item_ai(row["id"], "旧摘要", "时事")
        self.store.set_item_flags(row["id"], read=True, saved=True)
        self.store.put_items([dict(row, source_content="来源更正的完整正文。" * 50)])
        after = self.store.get_item(row["id"])
        self.assertNotIn("article_content", after)
        self.assertNotIn("article_summary", after)
        self.assertNotIn("ai_summary", after)
        self.assertTrue(after["read"] and after["saved"])

    def test_new_refresh_completes_article_before_ai(self):
        row = self.article()
        for source in self.store.list_sources():
            self.store.delete_source(source["id"])
        self.store.upsert_source(dict(SOURCE, id=None))
        with patch("zhigeng.engine.fetch_source", return_value=[row]), patch.object(self.engine, "_enrich_commentary", return_value=0), patch("zhigeng.credentials.get_secret", return_value="test-key"), patch("zhigeng.ai.curate", side_effect=self.curate) as ai:
            digest = self.engine.refresh()
        self.assertEqual(digest["item_ids"], [row["id"]])
        self.assertEqual(digest["ai_comments_ready"], 1)
        ai.assert_called_once()
        self.assertEqual(ai.call_args.args[0][0]["article_content"], BODY)
        self.assert_complete(self.store.get_item(row["id"]))

    def test_missing_and_busy_read_requests_are_explicit(self):
        self.assertEqual(self.engine.ensure_article_summary("missing")["status"], "missing")
        row = self.article()
        self.engine._lock.acquire()
        try:
            self.assertEqual(self.engine.ensure_article_summary(row["id"])["status"], "busy")
        finally:
            self.engine._lock.release()
        self.fetch.assert_not_called()

    def test_refresh_keeps_empty_raw_article_but_never_publishes_empty_card(self):
        row = self.article(reason="这是荐读理由，不是正文摘要。")
        for source in self.store.list_sources():
            self.store.delete_source(source["id"])
        self.store.upsert_source(dict(SOURCE, id=None))
        self.fetch.side_effect = ArticleContentError("暂无正文")
        with patch("zhigeng.engine.fetch_source", return_value=[row]), patch.object(self.engine, "_enrich_commentary", return_value=0), patch("zhigeng.ai.curate") as ai:
            digest = self.engine.refresh()
        self.assertEqual(digest["item_ids"], [])
        self.assertIn("暂无可读正文", digest["ai_status"])
        self.assertIsNotNone(self.store.get_item(row["id"]))
        ai.assert_not_called()


if __name__ == "__main__":
    unittest.main()
