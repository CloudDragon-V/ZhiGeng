"""Upgrade old databases without reviving removed integrations or losing history."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng import ai, assistant_service, commentary, sources
from zhigeng.assistant_actions import AssistantActionExecutor
from zhigeng.engine import Engine
from zhigeng.store import Store, now_iso, DEFAULT_SOURCES


class RetiredSourcesTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(Path(self.folder.name))
        self.store.save_settings({"profile": "保留我的兴趣与阅读节奏", "ai_enabled": False})
        self.old_sources = []
        with self.store._db() as db:
            for kind in ("zhihu", "zhihu_author"):
                row = {"name": "旧订阅", "kind": kind, "url": "https://www.zhihu.com/people/old-reader", "category": "时事", "enabled": True, "status": "旧状态"}
                ident = db.execute("INSERT INTO sources(data) VALUES (?)", (json.dumps(row, ensure_ascii=False),)).lastrowid
                self.old_sources.append(dict(row, id=ident))
        self.item = {"id": "historic-answer", "title": "已经保存的旧文章", "url": "https://www.zhihu.com/question/1/answer/2",
                     "platform": "zhihu", "source_kind": "zhihu_author", "author_id": "old-reader", "source_id": self.old_sources[1]["id"],
                     "source_name": "旧作者", "source_content": "完整保存在电脑上的原文段落。" * 40,
                     "summary": "保留原有摘要与阅读状态。", "ai_summary": "原来保存的AI摘要", "ai_appraisal": "原来保存的评议",
                     "fetched_at": now_iso(), "published_at": now_iso(), "category": "时事", "read": True, "saved": True}
        self.store.put_items([self.item])
        self.store.save_digest({"id": "historic-issue", "title": "旧一期", "created_at": now_iso(), "slot_key": "", "status": "ready", "item_ids": [self.item["id"]]})

    def snapshot(self):
        with self.store._db() as db:
            return {table: db.execute("SELECT * FROM " + table + " ORDER BY rowid").fetchall() for table in ("items", "digests", "settings", "ai_calls")}

    def test_upgrade_hides_and_disables_sources_preserving_exact_reading_records(self):
        before = self.snapshot()
        with patch("zhigeng.credentials.get_secret") as read_key, patch("zhigeng.credentials.delete_secret") as delete_key:
            upgraded = Store(Path(self.folder.name))
        read_key.assert_not_called(); delete_key.assert_not_called()
        self.assertEqual(before, self.snapshot())
        self.assertEqual(len(upgraded.list_sources()), len(DEFAULT_SOURCES))
        self.assertTrue(all(row["kind"] in ("rss", "bilibili", "github") for row in upgraded.list_sources()))
        with upgraded._db() as db:
            for old in self.old_sources:
                actual = json.loads(db.execute("SELECT data FROM sources WHERE id=?", (old["id"],)).fetchone()[0])
                expected = {key: value for key, value in old.items() if key != "id"}
                expected["enabled"] = False
                self.assertEqual(actual, expected)
        self.assertEqual(upgraded.get_item(self.item["id"])["ai_appraisal"], self.item["ai_appraisal"])
        self.assertTrue(upgraded.list_items(saved_only=True)[0]["saved"])
        self.assertEqual(upgraded.list_brief_items()[0]["id"], self.item["id"])
        Store(Path(self.folder.name))
        self.assertEqual(before, self.snapshot())

    def test_retired_source_types_cannot_be_added_or_fetched(self):
        for row in self.old_sources:
            with self.subTest(kind=row["kind"]), patch("zhigeng.sources.fetch_bytes") as network, patch("zhigeng.credentials.get_secret") as keys:
                with self.assertRaises(ValueError):
                    self.store.upsert_source({key: value for key, value in row.items() if key != "id"})
                with self.assertRaises(sources.SourceError):
                    sources.fetch_source(row)
                network.assert_not_called(); keys.assert_not_called()

    def test_refresh_never_fetches_retired_sources_or_reads_their_credentials(self):
        self.store = Store(Path(self.folder.name))
        with patch("zhigeng.engine.fetch_source", return_value=[]) as fetch, patch("zhigeng.credentials.get_secret") as keys:
            Engine(self.store).refresh()
        self.assertEqual(fetch.call_count, len(DEFAULT_SOURCES))
        self.assertTrue(all(call.args[0]["kind"] in ("rss", "bilibili", "github") for call in fetch.call_args_list))
        keys.assert_not_called()
        self.assertTrue(self.store.get_item(self.item["id"])["saved"])

    def test_legacy_article_can_be_read_without_background_platform_fetch(self):
        engine = Engine(self.store)
        with patch("zhigeng.engine.fetch_article_content") as network, patch("zhigeng.credentials.get_secret") as keys:
            result = engine.ensure_article_summary(self.item["id"], force=True)
        network.assert_not_called(); keys.assert_not_called()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["item"]["source_content"], self.item["source_content"])

    def test_commentary_uses_public_sources_without_any_credentials(self):
        with patch("zhigeng.commentary.search_news", return_value=[]) as news, patch("zhigeng.credentials.get_secret") as keys:
            Engine(self.store).find_commentary(self.item["id"], force=True)
        news.assert_called_once(); keys.assert_not_called()

    def test_assistant_cannot_reenable_retired_source_or_offer_subscription_action(self):
        self.store = Store(Path(self.folder.name))
        context = assistant_service._context_snapshot({"sources": self.old_sources}, self.store.get_settings(), self.store)
        self.assertEqual(context["sources"], [])
        raw = {"type": "subscribe_zhihu_author", "target_id": None, "changes": None, "page": None, "category": None}
        with self.assertRaises(ai.AIError):
            assistant_service.validate_actions([raw], "请关注这位作者", context)
        raw.update(type="navigate", page="authors")
        with self.assertRaises(ai.AIError):
            assistant_service.validate_actions([raw], "打开作者页", context)
        old = dict(self.old_sources[0], enabled=False)
        with self.assertRaises(ValueError):
            AssistantActionExecutor(self.store).apply([{"type": "set_source_enabled", "target_id": str(old["id"]), "changes": {"enabled": True}}], {"sources": [old]})
        self.assertNotIn("authors", assistant_service.PAGES)
        self.assertFalse(hasattr(ai, "plan_zhihu_queries"))
        self.assertFalse(hasattr(sources, "fetch_zhihu"))
        self.assertFalse(hasattr(commentary, "search_zhihu"))


if __name__ == "__main__":
    unittest.main()
