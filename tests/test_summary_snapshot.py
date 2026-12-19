"""An asynchronous editor cannot overwrite newer material or reader flags."""
from pathlib import Path
import tempfile
import unittest

from zhigeng.store import Store, now_iso
from brief_fixture_v026 import LONG_BRIEF
from test_appraisal_style_v014 import APPRAISAL


class SummarySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.item = {"id": "source", "title": "测试", "summary": "原有来源摘要",
                     "fetched_at": now_iso(), "content_scope": "source_summary"}
        self.store.put_items([self.item])
        self.item = self.store.get_item("source")

    def tearDown(self):
        self.temp.cleanup()

    def save(self, expected=None):
        return self.store.update_item_ai("source", LONG_BRIEF, "时事", appraisal=APPRAISAL,
                                         expected_item=expected or self.item, edited=True)

    def test_flags_and_attempt_state_do_not_invalidate_source_snapshot(self):
        self.store.record_summary_attempt("source", "pending", self.item)
        self.store.set_item_flags("source", read=True, saved=True)
        result = self.save()
        self.assertTrue(result["read"])
        self.assertTrue(result["saved"])
        self.assertEqual(result["summary_edit_status"], "ready")
        self.assertEqual(result["summary_edit_version"], 2)

    def test_new_source_rejects_stale_summary_and_attempt(self):
        self.store.update_article_content("source", {"article_content": "更新的文章正文"})
        for operation in (lambda: self.save(), lambda: self.store.record_summary_attempt("source", "failed", self.item)):
            with self.assertRaisesRegex(ValueError, "内容已更新"):
                operation()
        self.assertNotIn("ai_summary", self.store.get_item("source"))

    def test_new_ai_result_cannot_be_overwritten_by_an_older_request(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "内容已更新"):
            self.save()

    def test_source_change_resets_attempt_cooldown(self):
        self.store.record_summary_attempt("source", "failed", self.item)
        self.store.put_items([dict(self.item, summary="后续更新的来源摘要")])
        self.assertNotIn("summary_edit_checked_at", self.store.get_item("source"))
        self.store.record_summary_attempt("source", "local")
        self.store.update_article_content("source", {"article_content": "后来获取的正文"})
        self.assertNotIn("summary_edit_status", self.store.get_item("source"))

    def test_deleted_article_is_not_recreated(self):
        with self.store._db() as db:
            db.execute("DELETE FROM items WHERE id='source'")
        with self.assertRaisesRegex(ValueError, "不存在"):
            self.save()
        self.assertIsNone(self.store.get_item("source"))


if __name__ == "__main__":
    unittest.main()
