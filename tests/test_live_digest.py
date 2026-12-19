"""The next model call or public search must not delay a finished article."""
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from brief_fixture_v026 import LONG_BRIEF
from test_appraisal_style_v014 import APPRAISAL, MATERIAL
from zhigeng.appraisal import distinct_appraisals
from zhigeng.engine import Engine
from zhigeng.sources import build_item
from zhigeng.store import Store, now_iso


class LiveDigestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        self.engine = Engine(self.store)
        source = self.store.list_sources()[0]
        titles = ["城市首次出土谷物账本", "古代文字如何保存库存数量", "面包酿酒与苏美尔神话"]
        self.rows = [build_item(source, title, f"https://example.org/{i}", MATERIAL * 4, now_iso())
                     for i, title in enumerate(titles)]
        self.ids = [row["id"] for row in self.rows]
        self.enterContext(patch.object(self.store, "list_sources", return_value=[source]))
        self.enterContext(patch("zhigeng.engine.fetch_source", return_value=self.rows))
        self.enterContext(patch("zhigeng.engine.fetch_article_content", side_effect=AssertionError("offline")))
        self.key = self.enterContext(patch("zhigeng.credentials.get_secret", return_value="fixture"))
        self.public = self.enterContext(patch("zhigeng.commentary.collect", return_value=self.comments()))
        self.ai = self.enterContext(patch("zhigeng.ai.curate", side_effect=self.generate))
        self.events = []

    def comments(self):
        return dict(entries=[dict(title="公开解读", url="https://example.org/comment")],
                    searched_at=now_iso(), errors=[])

    def generate(self, articles, *args, **kwargs):
        return [dict(id=articles[0]["id"], summary=LONG_BRIEF, appraisal=APPRAISAL,
                     category="兴趣探索", attention="值得关注", quality="正常")], {}

    def received(self, snapshot):
        self.assertEqual(snapshot, self.store.get_digest(snapshot["id"]))
        visible = self.store.list_brief_items(content_only=True)
        self.assertEqual([row["id"] for row in visible], snapshot["item_ids"])
        self.assertEqual(snapshot["status"], "partial")
        self.assertIn("commentary", visible[0])
        if snapshot["generation_mode"] == "ai":
            self.assertEqual(visible[0]["ai_summary"], LONG_BRIEF)
            self.assertEqual(len(distinct_appraisals(visible[0]["ai_appraisal"])), 5)
        self.events.append(snapshot)

    def test_first_ready_while_second_ai_call_is_blocked(self):
        first = Event()
        waits = []

        def generate(articles, *args, **kwargs):
            if articles[0]["id"] != self.ids[0]:
                waits.append(first.wait(4))
            return self.generate(articles)

        def receive(snapshot):
            self.received(snapshot)
            if len(self.events) == 1:
                self.store.set_item_flags(snapshot["item_ids"][0], saved=True, read=True, feedback="useful")
                first.set()

        self.ai.side_effect = generate
        result = self.engine.refresh(on_item=receive)
        self.assertEqual(waits, [True, True])
        self.assertEqual([len(e["item_ids"]) for e in self.events], [1, 2, 3])
        self.assertEqual({e["id"] for e in self.events}, {result["id"]})
        self.assertEqual({e["created_at"] for e in self.events}, {result["created_at"]})
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["item_ids"], [e["item_ids"][0] for e in reversed(self.events)])
        self.assertEqual(self.store.list_digests(), [result])
        self.assertEqual((self.ai.call_count, self.public.call_count), (3, 3))
        self.assertEqual((result["ai_comments_ready"], result["commentary_items"]), (3, 3))
        item = self.store.get_item(self.ids[0])
        self.assertTrue(item["read"] and item["saved"])
        self.assertEqual(item["feedback"], "useful")

    def test_source_only_publishes_fast_result_before_slow_public_comment(self):
        self.store.save_settings({"ai_enabled": False})
        first = Event()
        waits = []

        def lookup(item, *args, **kwargs):
            if item["id"] != self.ids[1]:
                waits.append(first.wait(4))
            return self.comments()

        def receive(snapshot):
            self.received(snapshot)
            first.set()

        self.public.side_effect = lookup
        result = self.engine.refresh(on_item=receive)
        self.assertEqual(waits, [True, True])
        self.assertEqual(self.events[0]["item_ids"], [self.ids[1]])
        self.assertEqual(result["item_ids"], self.events[-1]["item_ids"])
        self.assertEqual(result["ai_comments_disabled"], 3)
        self.ai.assert_not_called()

    def test_incomplete_ai_is_never_announced_and_failing_search_keeps_five_comments(self):
        def generate(articles, *args, **kwargs):
            reply, usage = self.generate(articles)
            if articles[0]["id"] == self.ids[1]:
                reply[0]["appraisal"] = "只有一条评论"
            return reply, usage

        self.ai.side_effect = generate
        self.public.side_effect = RuntimeError("offline")
        result = self.engine.refresh(on_item=self.received)
        self.assertEqual(len(self.events), 2)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["ai_generation_failed"], 1)
        self.assertEqual(result["ai_comments_ready"], 2)
        self.assertEqual(set(result["item_ids"]), {self.ids[0], self.ids[2]})
        self.assertEqual(self.ai.call_count, 3)

    def test_delete_issue_during_delivery_suppresses_later_updates(self):
        self.key.return_value = ""
        def receive(snapshot):
            self.received(snapshot)
            self.store.set_digest_deleted(snapshot["id"])
        result = self.engine.refresh(on_item=receive)
        self.assertEqual(len(self.events), 1)
        self.assertTrue(result["deleted"])
        self.assertEqual(self.store.list_digests(), [])
        self.assertEqual(self.store.list_brief_items(), [])
        self.store.set_digest_deleted(result["id"], False)
        self.assertEqual(self.store.get_digest(result["id"])["item_ids"], self.events[0]["item_ids"])
        self.ai.assert_not_called()

    def test_one_source_changes_while_comments_are_pending(self):
        self.store.save_settings({"ai_enabled": False})
        changed = self.ids[0]

        def lookup(row, *args, **kwargs):
            if row["id"] == changed:
                self.store.put_items([dict(row, title="出版社已更正标题", summary="更正后的正文" * 40)])
            return self.comments()

        self.public.side_effect = lookup
        result = self.engine.refresh(on_item=self.received)
        self.assertEqual(set(result["item_ids"]), set(self.ids[1:]))
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.store.get_item(changed)["title"], "出版社已更正标题")
        self.assertNotIn("commentary", self.store.get_item(changed))

    def test_no_key_and_no_search_hits_still_emit_every_source_article_once(self):
        self.key.return_value = ""
        self.public.return_value = dict(entries=[], errors=[], searched_at=now_iso())
        result = self.engine.refresh(on_item=self.received)
        self.assertEqual(result["generation_mode"], "source_only")
        self.assertEqual(result["commentary_items"], 0)
        self.assertEqual(result["ai_comments_disabled"], 3)
        self.assertEqual(len(self.events), 3)
        self.assertEqual([e["item_ids"][0] for e in reversed(self.events)], result["item_ids"])
        self.assertEqual(set(result["item_ids"]), set(self.ids))
        self.ai.assert_not_called()

    def test_dismiss_and_reopen_never_reactivates_an_article(self):
        def receive(snapshot):
            self.events.append(snapshot)
            if len(self.events) == 1:
                self.store.set_item_flags(snapshot["item_ids"][0], dismissed=True)

        result = self.engine.refresh(on_item=receive)
        removed = self.events[0]["item_ids"][0]
        visible = Store(self.store.data_dir).list_brief_items()
        self.assertEqual(len(self.events), 3)
        self.assertEqual([r["id"] for r in visible], [i for i in result["item_ids"] if i != removed])
        self.assertTrue(self.store.get_item(removed)["dismissed"])

    def test_interruption_preserves_last_committed_draft(self):
        self.store.save_settings({"ai_enabled": False})
        def receive(snapshot):
            self.received(snapshot)
            raise RuntimeError("UI closed")
        with self.assertRaisesRegex(RuntimeError, "UI closed"):
            self.engine.refresh(on_item=receive)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(Store(self.store.data_dir).list_digests(), self.events)
        self.assertFalse(self.engine._lock.locked())

    def test_scheduled_refresh_remains_atomic(self):
        result = self.engine.refresh(slot_key="2026-12-12:morning", on_item=self.received)
        self.assertEqual(self.events, [])
        self.assertEqual(result["item_ids"], self.ids)
        self.assertEqual(self.store.list_digests(), [result])
