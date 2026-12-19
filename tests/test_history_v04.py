"""User-visible combined history, deletion and refresh preservation."""
import io
import json
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, call
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from zhigeng.engine import Engine, select_items
from zhigeng.article_content import ArticleContentError
from zhigeng.sources import SourceError, build_item, parse_rss
from zhigeng.store import Store, now_iso


SOURCE = {"id": 1, "name": "本地测试来源", "kind": "rss", "url": "https://example.org/feed", "category": "时事"}


def item(number, title=None):
    return build_item(SOURCE, title or f"独立报道{number}", f"https://example.org/{number}", "有足够背景的来源材料。", now_iso())


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.secret = patch("zhigeng.credentials.get_secret", return_value="")
        self.secret.start()
        # This suite verifies search orchestration, not live page retrieval.
        self.article_fetch = patch("zhigeng.engine.fetch_article_content", side_effect=ArticleContentError("测试正文暂不可用"))
        self.article_fetch.start()

    def tearDown(self):
        self.secret.stop()
        self.article_fetch.stop()
        self.temp.cleanup()

    def digest(self, name, ids, day=1):
        self.store.save_digest({"id": name, "created_at": f"2026-11-{day:02d}T20:00:00+08:00", "item_ids": ids, "slot_key": "", "status": "ready"})

    def test_combined_history_keeps_published_order_after_read(self):
        rows = [item(i) for i in range(5)]
        self.store.put_items(rows)
        self.digest("older", [rows[0]["id"], rows[1]["id"]], 1)
        self.digest("newer", [rows[2]["id"], rows[1]["id"], rows[3]["id"]], 2)
        self.store.set_item_flags(rows[2]["id"], read=True)
        shown = self.store.list_brief_items()
        self.assertEqual([x["id"] for x in shown], [rows[2]["id"], rows[1]["id"], rows[3]["id"], rows[0]["id"]])
        self.assertEqual(self.store.count_brief_items(), 4)
        self.assertNotIn(rows[4]["id"], [x["id"] for x in shown])
        self.assertEqual([x["id"] for x in self.store.list_brief_items(digest_id="newer")], [rows[2]["id"], rows[1]["id"], rows[3]["id"]])

    def test_pagination_and_ai_category_are_applied_to_entire_history(self):
        rows = [item(i) for i in range(45)]
        self.store.put_items(rows)
        for i, row in enumerate(rows):
            self.digest(str(i), [row["id"]], i % 27 + 1)
            self.store.update_item_ai(row["id"], "摘要", "个人发展" if i % 2 else "时事")
        self.assertEqual(len(self.store.list_digests(limit=None)), 45)
        self.assertEqual(self.store.count_brief_items(category="个人发展"), 22)
        first = self.store.list_brief_items(limit=7, category="个人发展")
        second = self.store.list_brief_items(limit=7, offset=7, category="个人发展")
        all_items = self.store.list_brief_items(limit=100, category="个人发展")
        self.assertEqual([x["id"] for x in first + second], [x["id"] for x in all_items[:14]])
        self.assertEqual(self.store.list_brief_items(digest_id="unknown"), [])

    def test_hidden_issue_removes_only_its_unique_items_and_keeps_saved(self):
        a, b, c = [item(i) for i in range(3)]
        self.store.put_items([a,b,c])
        self.digest("old", [a["id"],b["id"]])
        self.digest("new", [b["id"],c["id"]], 2)
        self.store.set_item_flags(a["id"], saved=True)
        self.store.set_digest_deleted("old")
        self.assertEqual(self.store.count_brief_items(), 2)
        self.assertEqual(self.store.count_brief_items(digest_id="old"), 0)
        self.assertEqual(self.store.list_items(saved_only=True)[0]["id"], a["id"])
        self.store.set_item_flags(b["id"], dismissed=True)
        self.assertEqual([x["id"] for x in self.store.list_brief_items()], [c["id"]])
        self.store.set_digest_deleted("old", False)
        self.assertEqual(self.store.count_brief_items(), 2)

    def test_refetch_does_not_move_old_brief_ahead_of_newer_brief(self):
        a,b = [item(i) for i in range(2)]
        self.store.put_items([a,b])
        self.digest("old", [a["id"]], 1)
        self.digest("new", [b["id"]], 2)
        self.store.put_items([dict(a, fetched_at="2026-11-27T23:00:00+08:00")])
        self.assertEqual([x["id"] for x in self.store.list_brief_items()], [b["id"], a["id"]])

    def test_changed_full_text_invalidates_cached_conclusions_without_losing_flags(self):
        for index, field in enumerate(("source_content", "content")):
            with self.subTest(field=field):
                original=dict(item(index), **{field:"原始正文", "ai_summary":"旧摘要", "ai_reason":"旧理由", "ai_category":"个人发展", "verification":{"result":"旧核查"}, "commentary":{"result":"旧评论"}})
                self.store.put_items([original])
                self.store.set_item_flags(original["id"], read=True, saved=True)
                self.store.put_items([dict(original, **{field:"更正后的正文"})])
                changed=self.store.get_item(original["id"])
                self.assertTrue(changed["read"])
                self.assertTrue(changed["saved"])
                for cached in ("ai_summary", "ai_reason", "ai_category", "verification", "commentary"):
                    self.assertNotIn(cached, changed)

    def test_two_refreshes_keep_both_issues_in_combined_feed(self):
        self.store.save_settings({"ai_enabled":False})
        for source in self.store.list_sources():
            self.store.delete_source(source["id"])
        self.store.upsert_source(dict(SOURCE, id=None))
        first = item(1, "海洋观测船完成深海样本采集")
        second = item(2, "城市公共图书馆推出周末延时开放")
        first["summary"] = "海洋观测船完成本轮深海样本采集，采集材料包括海水与沉积物。科研团队将对这些样本进行分析，用于了解当地海洋环境的变化。"
        second["summary"] = "城市公共图书馆宣布周末延时开放，新增晚间阅览时段，同时保留原来的借还书服务。读者可以在工作和学习结束后到馆使用阅览空间。"
        engine = Engine(self.store)
        with patch("zhigeng.engine.fetch_source", side_effect=[[first],[second]]), patch.object(engine, "_enrich_commentary", return_value=0):
            one = engine.refresh()
            two = engine.refresh()
        self.assertNotEqual(one["id"],two["id"])
        self.assertEqual(len(self.store.list_digests(None)),2)
        self.assertEqual({x["id"] for x in self.store.list_brief_items()}, {first["id"],second["id"]})

    def test_old_daily_limits_no_longer_stop_requests(self):
        for old_limit in (0,4):
            with self.store._db() as db:
                settings=self.store.get_settings()
                settings["daily_ai_calls"]=old_limit
                db.execute("UPDATE settings SET data=? WHERE id=1", (json.dumps(settings),))
            self.assertIsNone(self.store.get_settings()["daily_ai_calls"])
            for _ in range(6):
                self.assertIsNotNone(self.store.reserve_ai_call(old_limit))
        self.assertEqual(self.store.stats()["ai_calls_today"],12)

    def test_only_text_models_can_be_saved(self):
        for model in ("chatgpt-image-latest", "text-embedding-3-large", "tts-1", "whisper-1"):
            with self.subTest(model=model), self.assertRaisesRegex(ValueError,"文字简报"):
                self.store.save_settings({"openai_model":model})
        self.store.save_settings({"openai_model":"my/custom-text-model"})
        self.assertEqual(self.store.get_settings()["openai_model"],"my/custom-text-model")





class RichRSSTests(unittest.TestCase):
    def test_encoded_content_is_kept_separately_from_stable_summary(self):
        content="资料中的长篇内容。"*100
        xml=f'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item><title>完整材料</title><link>https://example.org/long</link><description>这是来源摘要</description><content:encoded><![CDATA[<p>{content}</p>]]></content:encoded></item></channel></rss>'
        row=parse_rss(xml.encode(),SOURCE)[0]
        self.assertEqual(row["summary"],"这是来源摘要")
        self.assertEqual(row["source_content"],content)
        self.assertEqual(row["content_scope"],"source_full_text")


if __name__ == "__main__": unittest.main()
