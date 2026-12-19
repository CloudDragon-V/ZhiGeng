"""Public persistence boundaries retained by the shared item transaction."""
from pathlib import Path
import tempfile
import unittest

from zhigeng.store import Store


class StoreEditBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.item = {"id": "article", "title": "缓存文章", "summary": "来源摘要",
                     "url": "https://example.org/article", "fetched_at": "2026-12-02T08:00:00+08:00",
                     "category": "时事", "ai_summary": "已有整理", "ai_appraisal": "已有评议"}
        self.store.put_items([self.item])

    def test_missing_item_keeps_each_public_method_contract(self):
        self.assertIsNone(self.store.set_item_flags("missing", saved=True))
        self.assertIsNone(self.store.update_article_content("missing", {"article_content": "正文"}))
        self.assertIsNone(self.store.update_item_ai("missing", "摘要", "时事"))
        required = (
            lambda: self.store.update_item_ai("missing", "摘要", "时事", expected_item=self.item),
            lambda: self.store.record_summary_attempt("missing", "pending"),
            lambda: self.store.save_appraisal("missing", "来源给出了可以保留的具体内容。"),
            lambda: self.store.set_ai_comments_state("missing", "failed"),
            lambda: self.store.save_commentary("missing", {"entries": []}),
        )
        for operation in required:
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "^文章不存在$"):
                operation()
        self.assertEqual(len(self.store.all_items()), 1)

    def test_failed_body_save_keeps_entire_cached_item_and_releases_write_lock(self):
        before = self.store.get_item("article")
        # Updating body content invalidates derived fields before serialization.
        # If serialization fails, none of those in-memory edits may persist.
        with self.assertRaises(TypeError):
            self.store.update_article_content("article", {"article_content": {"not JSON serializable"}})
        self.assertEqual(self.store.get_item("article"), before)
        self.store.set_item_flags("article", saved=True)
        self.assertEqual(self.store.get_item("article"), dict(before, saved=True))

    def test_flag_conversion_failure_does_not_commit_earlier_flags(self):
        class BadFlag:
            def __bool__(self):
                raise ValueError("flag conversion failed")

        before = self.store.get_item("article")
        with self.assertRaisesRegex(ValueError, "flag conversion failed"):
            self.store.set_item_flags("article", read=True, saved=BadFlag())
        self.assertEqual(self.store.get_item("article"), before)
        self.store.record_summary_attempt("article", "pending")
        self.assertEqual(self.store.get_item("article")["summary_edit_status"], "pending")


if __name__ == "__main__":
    unittest.main()
