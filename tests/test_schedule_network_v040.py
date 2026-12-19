"""Exercise the automatic run boundary without connecting to feeds or AI."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from zhigeng import ai
from zhigeng.engine import Engine, AUTO_SOURCE_LIMIT
from zhigeng.store import Store, now_iso
from test_backend import make_item
from test_digest_generation_v026 import answer


MORNING = "2026-12-18:morning"
EVENING = "2026-12-18:evening"


def claim_in_process(root, barrier):
    store = Store(root)
    barrier.wait(timeout=20)
    return store.acquire_slot(MORNING)


def feed(source):
    row = make_item(source["id"], source)
    # Distinct fixture headlines keep the similarity filter from collapsing the batch.
    row["title"] = "独立报道 " + sha256(str(source["id"]).encode()).hexdigest()[:20]
    return [dict(row, content_scope="source_full_text", source_content=row["summary"])]


class AutomaticRuns(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root)
        self.store.save_settings({"ai_enabled": True, "max_items": 10})
        self.engine = Engine(self.store)
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value="fixture"))
        self.fetch = self.enterContext(patch("zhigeng.engine.fetch_source", side_effect=feed))
        self.enterContext(patch("zhigeng.engine.fetch_article_content", return_value={}))
        self.enterContext(patch.object(Engine, "_enrich_commentary", return_value=0))
        self.http = self.enterContext(patch("zhigeng.ai.urlopen", side_effect=TimeoutError()))

    def test_legacy_failed_slot_outside_visible_history(self):
        for i in range(120):
            self.store.save_digest(dict(id=str(i), created_at=now_iso(), status="failed",
                slot_key=MORNING if i < 19 else "", item_ids=[], deleted=i < 19))
        other = Store(self.root)
        self.assertIn(MORNING, other.attempted_slots())
        result = Engine(other).refresh(MORNING)
        self.assertEqual(result["id"], "18")
        self.assertTrue(result["already_attempted"])
        self.assertFalse(result["already_completed"])
        self.fetch.assert_not_called()
        self.http.assert_not_called()

    def test_interrupted_run_stays_closed_on_restart(self):
        with patch.object(self.engine, "_refresh", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.engine.refresh(MORNING)
        with self.store._db() as db:
            db.execute("UPDATE refresh_locks SET created_at='2026-12-18T08:00:00+08:00'")
        other = Store(self.root)
        self.assertIn(MORNING, other.attempted_slots())
        self.assertNotIn(MORNING, other.completed_slots())
        self.assertEqual(Engine(other).refresh(MORNING)["status"], "skipped")
        self.fetch.assert_not_called()
        self.assertTrue(other.acquire_slot(EVENING))
        self.assertTrue(other.acquire_slot("2026-12-19:morning"))

    def test_independent_processes_only_one_claim_and_no_retry_after_exit(self):
        context = get_context("spawn")
        with context.Manager() as manager, context.Pool(4) as pool:
            barrier = manager.Barrier(4)
            claims = pool.starmap(claim_in_process, [(self.root, barrier)] * 4)
        self.assertEqual(claims.count(True), 1)
        self.assertTrue(self.engine.refresh(MORNING)["already_attempted"])
        self.fetch.assert_not_called()

    def test_simultaneous_clients_cannot_resubmit_after_failure(self):
        engines = [Engine(Store(self.root)) for _ in range(5)]
        barrier = Barrier(len(engines))
        self.fetch.side_effect = OSError("offline")

        def refresh(engine):
            barrier.wait(timeout=10)
            return engine.refresh(MORNING)

        with ThreadPoolExecutor(max_workers=len(engines)) as pool:
            results = list(pool.map(refresh, engines))
        self.assertEqual(sum(bool(row.get("already_attempted")) for row in results), 4)
        self.assertEqual(self.fetch.call_count, AUTO_SOURCE_LIMIT)
        self.assertEqual(len(self.store.list_digests()), 1)
        self.assertEqual(self.store.slot_digest(MORNING)["status"], "failed")
        self.assertTrue(self.engine.refresh(MORNING)["already_attempted"])
        self.assertEqual(self.fetch.call_count, AUTO_SOURCE_LIMIT)
        self.http.assert_not_called()
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM refresh_locks").fetchone()[0], 0)

    def test_timeout_stops_batch_and_later_slot_rotates(self):
        for slot in (MORNING, EVENING):
            result = self.engine.refresh(slot)
            self.assertEqual((result["status"], result["ai_generation_failed"]), ("failed", 1))
            self.assertIn("停止", result["ai_status"])
            self.assertTrue(Engine(Store(self.root)).refresh(slot)["already_attempted"])
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(self.fetch.call_count, 2 * AUTO_SOURCE_LIMIT)
        sources = [c.args[0]["id"] for c in self.fetch.call_args_list]
        self.assertGreater(len(set(sources)), AUTO_SOURCE_LIMIT)

    def test_bad_credentials_or_service_outage_stop_after_one_ai_call(self):
        failures = [HTTPError(ai.ENDPOINT, code, "fixture", None, None)
                    for code in (401, 402, 403, 404, 429, 500, 503)] + [URLError("offline")]
        for i, failure in enumerate(failures, 1):
            with self.subTest(error=failure):
                self.http.side_effect = failure
                result = self.engine.refresh(f"2026-12-{i:02d}:morning")
                self.assertEqual(result["ai_generation_failed"], 1)
                self.assertEqual(self.http.call_count, i)
                self.assertEqual(result["status"], "failed")

    def test_bad_output_stops_after_three_and_gesture_uses_one_batch(self):
        with patch("zhigeng.ai.curate", side_effect=ai.AIError("invalid")) as curate:
            result = self.engine.refresh(only_new=True)
            self.assertEqual(curate.call_count, 3)
            self.assertEqual(self.fetch.call_count, 16)
            self.assertEqual(result["ai_generation_failed"], 3)
            self.assertEqual(self.store.list_digests(), [])

    def test_one_good_result_resets_the_failure_streak_and_is_published(self):
        calls = []

        def curate(rows, *args, **kwargs):
            calls.append(rows[0]["id"])
            if len(calls) == 3:
                return [answer(id_=calls[-1])], {}
            raise ai.AIError("invalid")

        with patch("zhigeng.ai.curate", side_effect=curate):
            result = self.engine.refresh(MORNING)
        self.assertEqual(len(calls), 6)
        self.assertEqual(result["item_ids"], [calls[2]])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["ai_generation_failed"], 5)
        self.assertIn(MORNING, self.store.completed_slots())
