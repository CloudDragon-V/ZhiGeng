"""Gated public downloads and offline model replies for the manual feed."""
from datetime import datetime, timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from test_appraisal_style_v014 import MATERIAL, APPRAISAL, IMPACT
from test_engine_v013 import TITLES
from zhigeng import engine
from zhigeng.sources import build_item
from zhigeng.store import Store, now_iso, CATEGORIES, SHANGHAI


class ManualRefresh(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(self.enterContext(TemporaryDirectory())))
        self.store.save_settings({"ai_enabled": False, "schedule_enabled": False, "max_items": 3})
        self.worker = engine.Engine(self.store)
        self.addCleanup(self.worker._feeds.shutdown)
        self.addCleanup(self.worker._pages.shutdown)
        self.gate = Event()
        self.addCleanup(self.gate.set)
        self.sources = [dict(s, category=CATEGORIES[i % 4], kind="rss")
                        for i, s in enumerate(self.store.list_sources()[:14])]
        self.enterContext(patch.object(self.store, "list_sources", return_value=self.sources))
        self.fetch = self.enterContext(patch("zhigeng.engine.fetch_source", side_effect=self.feed))
        self.page = self.enterContext(patch("zhigeng.engine.fetch_article_content", side_effect=self.read_page))
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value="fixture"))
        self.comments = self.enterContext(patch("zhigeng.commentary.collect", return_value={
            "entries": [], "errors": [], "searched_at": now_iso()}))
        self.model = self.enterContext(patch("zhigeng.ai.curate", side_effect=AssertionError("offline")))
        self.events = []

    def feed(self, source):
        i = self.sources.index(source)
        title = ("开源 " if i % 4 == 1 else "") + TITLES[i]
        # The fast fixtures carry a whole article. A bare RSS description now
        # requires a separate page fetch regardless of its old AI summary.
        return [dict(build_item(source, title, f"https://example.org/{i}", MATERIAL * 4, now_iso()),
                     content_scope="source_full_text")]

    def read_page(self, row):
        self.gate.wait(5)
        return {"text": MATERIAL * 5, "status": "ready"}

    def record(self, snapshot):
        self.events.append(snapshot)
        self.assertEqual(self.store.get_digest(snapshot["id"]), snapshot)
        self.assertEqual(self.store.list_brief_items()[0]["id"], snapshot["item_ids"][0])

    def test_slow_source_and_slow_page_do_not_delay_ten_good_items(self):
        arrived = Event()
        def fetch(source):
            if source == self.sources[0]:
                arrived.set()
                self.gate.wait(5)
            item = self.feed(source)[0]
            if source == self.sources[1]:
                item["summary"] = ""
            return [item]
        self.fetch.side_effect = fetch
        issue = self.worker.refresh(on_item=self.record)
        self.assertTrue(arrived.is_set())
        self.assertFalse(self.gate.is_set())
        self.assertEqual(self.page.call_count, 1)
        self.assertEqual(len(self.events), 10)
        self.assertEqual(issue["item_ids"], [e["item_ids"][0] for e in reversed(self.events)])
        self.assertEqual(self.store.get_settings()["max_items"], 3)
        items = self.store.list_brief_items()
        self.assertEqual(len({r["source_id"] for r in items}), 10)
        self.assertEqual({r["category"] for r in items}, set(CATEGORIES))
        self.gate.set()
        self.worker._feeds.shutdown()
        self.worker._pages.shutdown()
        self.assertIsNone(self.store.get_item(self.feed(self.sources[0])[0]["id"]))
        self.assertFalse(self.store.get_item(self.feed(self.sources[1])[0]["id"]).get("article_content"))
        self.assertEqual(self.store.get_digest(issue["id"]), issue)

    def test_recent_unpublished_item_can_arrive_while_new_sources_are_waiting(self):
        fresh = self.feed(self.sources[2])[0]
        stale_time = (datetime.now(SHANGHAI) - timedelta(hours=10)).isoformat()
        self.store.put_items([fresh,
                              dict(fresh, id="disabled", source_id=950, title="停用订阅来源不可发布"),
                              dict(fresh, id="stale", published_at=stale_time, title="过期缓存不可发布"),
                              dict(fresh, id="removed", url="https://example.org/removed", dismissed=True, title="已删条目不可发布"),
                              dict(fresh, id="read", read=True, title="已读条目不可发布")])
        waits = []
        def fetch(source):
            waits.append(self.gate.wait(5))
            return self.feed(source)
        self.fetch.side_effect = fetch
        def open_gate(snapshot):
            self.record(snapshot)
            self.gate.set()
        issue = self.worker.refresh(on_item=open_gate)
        self.assertTrue(waits and all(waits))
        self.assertEqual(self.events[0]["item_ids"], [fresh["id"]])
        self.assertEqual(len(set(issue["item_ids"])), 10)
        self.assertFalse({"disabled", "stale", "removed", "read"} & set(issue["item_ids"]))
        self.assertGreater(issue["successful_sources"], 0)
        self.model.assert_not_called()

    def test_bad_ai_answer_does_not_charge_extra_or_block_other_nine(self):
        self.store.save_settings({"ai_enabled": True, "max_items": 20})
        attempts = count()
        def model(rows, *args, **kwargs):
            return [dict(id=rows[0]["id"], impact=IMPACT,
                         appraisal="只返回一条" if next(attempts) == 0 else APPRAISAL)], {}
        self.model.side_effect = model
        issue = self.worker.refresh(on_item=self.record)
        self.assertEqual(issue["status"], "partial")
        self.assertEqual((issue["ai_generation_failed"], issue["ai_comments_ready"]), (1, 9))
        self.assertEqual(len(self.events), 9)
        self.assertEqual(self.model.call_count, 10)
        self.assertEqual(self.store.stats()["ai_calls_today"], 10)
        self.assertTrue(all(self.store.get_item(key)["ai_impact"] == IMPACT for key in issue["item_ids"]))
        self.assertEqual(len({call.args[0][0]["id"] for call in self.model.call_args_list}), 10)
        self.assertEqual(len(self.store.list_brief_items(content_only=True)), 9)

    def test_rotation_prefers_unchecked_in_each_category_and_github(self):
        for source in self.sources[:4]:
            source["last_checked"] = now_iso()
        self.sources[-1]["kind"] = "github"
        order = list(self.worker._feed_order(self.sources))
        self.assertEqual(order[0], self.sources[-1])
        self.assertEqual({s["category"] for s in order[1:5]}, set(CATEGORIES))
        self.assertFalse(any(s.get("last_checked") for s in order[1:5]))
        self.assertCountEqual(order,self.sources)
