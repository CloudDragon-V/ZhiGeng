"""Appraisal persistence, source invalidation and stale-result protection."""
from pathlib import Path
import tempfile
import unittest

from zhigeng.store import Store


class DiscussionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.store = Store(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def article(self, item_id="article", **fields):
        row = {"id": item_id, "title": "文章标题", "url": "https://example.org/article",
               "summary": "文章摘要", "source_content": "已抓取的来源正文", "source_name": "测试来源",
               "fetched_at": "2026-11-28T08:00:00+08:00", "category": "时事"}
        row.update(fields)
        return row

    def test_appraisal_is_persisted_and_unchanged_refetch_preserves_it(self):
        row = self.article()
        self.store.put_items([row])
        self.store.save_appraisal(row["id"], "这则信息值得留意。", self.store.get_item(row["id"]))
        self.store.set_item_flags(row["id"], read=True, saved=True)
        self.store.put_items([dict(row, fetched_at="2026-11-28T20:00:00+08:00")])
        restored = Store(self.path).get_item(row["id"])
        self.assertEqual(restored["ai_appraisal"], "这则信息值得留意。")
        self.assertTrue(restored["read"])
        self.assertTrue(restored["saved"])

    def test_source_material_change_invalidates_old_appraisal(self):
        row = self.article()
        self.store.put_items([row])
        self.store.save_appraisal(row["id"], "旧材料的评议。")
        self.store.put_items([dict(row, source_content="来源已更正正文内容")])
        self.assertFalse(self.store.get_item(row["id"]).get("ai_appraisal"))

    def test_retrieved_body_change_invalidates_old_appraisal(self):
        row = self.article()
        self.store.put_items([row])
        self.store.save_appraisal(row["id"], "旧材料的评议。")
        self.store.update_article_content(row["id"], {"article_content": "后来取得的完整正文"})
        self.assertFalse(self.store.get_item(row["id"]).get("ai_appraisal"))

    def test_appraisal_generated_from_stale_source_text_is_rejected(self):
        for field in ("summary", "source_content", "content"):
            with self.subTest(field=field):
                row = self.article(item_id=field, **{field: "生成时的来源文本"})
                self.store.put_items([row])
                expected = self.store.get_item(row["id"])
                self.store.put_items([dict(row, **{field: "生成期间来源已更新"})])
                with self.assertRaises(ValueError):
                    self.store.save_appraisal(row["id"], "基于过期材料的评议。", expected)
                self.assertFalse(self.store.get_item(row["id"]).get("ai_appraisal"))

    def test_appraisal_generated_from_stale_retrieved_text_is_rejected(self):
        for field in ("article_content", "article_summary"):
            with self.subTest(field=field):
                row = self.article(item_id=field)
                self.store.put_items([row])
                self.store.update_article_content(row["id"], {field: "生成时的正文内容"})
                expected = self.store.get_item(row["id"])
                self.store.update_article_content(row["id"], {field: "生成期间正文已更新"})
                with self.assertRaises(ValueError):
                    self.store.save_appraisal(row["id"], "基于过期正文的评议。", expected)
                self.assertFalse(self.store.get_item(row["id"]).get("ai_appraisal"))


if __name__ == "__main__":
    unittest.main()
