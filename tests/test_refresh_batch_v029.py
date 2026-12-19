"""Offline ingestion tests. A failed feed may not poison its neighbours."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from zhigeng.engine import Engine
from zhigeng.sources import build_item, SourceError
from zhigeng.store import Store


class RefreshBatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))
        self.store.save_settings({"ai_enabled": False, "schedule_enabled": False})
        self.engine = Engine(self.store)
        self.sources = self.store.list_sources()

    def test_catalog_uses_bounded_writes_and_progress_follows_commit(self):
        checked = []

        def progress(message):
            if "获取 0 条" in message and not checked:
                with sqlite3.connect(self.store.path, timeout=0, autocommit=True) as db:
                    db.execute("BEGIN IMMEDIATE")
                    checked.append(db.execute("SELECT count(*) FROM sources WHERE json_extract(data,'$.last_checked') != ''").fetchone()[0])
                    db.execute("ROLLBACK")
                db.close()

        with patch("zhigeng.engine.fetch_source", return_value=[]) as fetch, \
                patch.object(self.store, "source_batch", wraps=self.store.source_batch) as batch:
            result = self.engine.refresh(progress=progress)
        self.assertEqual(result["successful_sources"], len(self.sources))
        self.assertEqual(fetch.call_count, len(self.sources))
        self.assertEqual(batch.call_count, (len(self.sources) + 7) // 8)
        self.assertEqual(checked, [8])
        for source in self.store.list_sources():
            self.assertEqual(source["status"], "正常 · 获取 0 条")

    def test_rollback_only_corrupt_rows_with_other_success_warning_and_failure(self):
        class PartialFeed(list):
            warning = "只取得前一页"

        a, b, c, d = self.sources[:4]
        text = "博物馆新展厅展示刚完成修复的铜镜，现场设有供游客体验的制镜工具和制作流程展示。" * 6
        kept = build_item(a, "博物馆铜镜展览开幕", "https://example.org/kept", text)
        dropped = build_item(b, "第二场展览", "https://example.org/dropped", text)
        self.store.put_items([kept])
        self.store.set_item_flags(kept["id"], saved=True, read=True)

        def fetch(source):
            if source == a:
                return [kept]
            if source == b:
                return [dropped, dict(dropped, id="broken", extra=object())]
            if source == c:
                raise SourceError("订阅格式错误")
            return PartialFeed()

        with patch.object(self.store, "list_sources", return_value=[a, b, c, d]), \
                patch("zhigeng.engine.fetch_source", fetch), \
                patch.object(self.engine, "_enrich_commentary", return_value=0):
            issue = self.engine.refresh()
        self.assertEqual((issue["successful_sources"], issue["fetched_count"]), (2, 1))
        self.assertEqual(issue["item_ids"], [kept["id"]])
        self.assertIsNone(self.store.get_item(dropped["id"]))
        saved = self.store.get_item(kept["id"])
        self.assertTrue(saved["read"] and saved["saved"])
        status = {s["id"]: s["status"] for s in self.store.list_sources()}
        self.assertEqual(status[a["id"]], "正常 · 获取 1 条")
        self.assertTrue(status[b["id"]].startswith("失败 · "))
        self.assertEqual(status[c["id"]], "失败 · 订阅格式错误")
        self.assertEqual(status[d["id"]], "部分完成 · 获取 0 条 · 只取得前一页")

    def test_sqlite_constraint_rolls_back_insert_and_replaced_row_only_for_that_feed(self):
        a, b, c = self.sources[:3]
        row = build_item(b, "馆藏修复", "https://example.org/art", "旧版")
        self.store.put_items([row])
        self.store.set_item_flags(row["id"], saved=True)
        before = self.store.get_item(row["id"])
        with self.store.source_batch() as save:
            save(a["id"], [dict(row, id="before")], "正常")
            with self.assertRaises(sqlite3.IntegrityError):
                save(b["id"], [dict(row, summary="新版"), dict(row, id="invalid", fetched_at=None)], "正常")
            save(b["id"], [], "失败")
            save(c["id"], [dict(row, id="after")], "正常")
        self.assertEqual(self.store.get_item(row["id"]), before)
        self.assertIsNone(self.store.get_item("invalid"))
        self.assertEqual(len(self.store.items_by_ids(["before", "after"])), 2)
        self.assertEqual([s["status"] for s in self.store.list_sources()[:3]], ["正常", "失败", "正常"])

    def test_transaction_abort_cannot_publish_uncommitted_success(self):
        a, b = self.sources[:2]
        row = build_item(a, "藏品展览", "https://example.org/abort", "记录")
        with self.store._db() as db:
            db.execute("""CREATE TRIGGER force_abort BEFORE INSERT ON items
                          WHEN NEW.id='abort' BEGIN SELECT RAISE(ROLLBACK, 'storage abort'); END""")
        with self.assertRaises(sqlite3.DatabaseError), self.store.source_batch() as save:
            save(a["id"], [row], "正常")
            try:
                save(b["id"], [dict(row, id="abort")], "正常")
            except sqlite3.DatabaseError:
                save(b["id"], [], "失败")
        self.assertIsNone(self.store.get_item(row["id"]))
        self.assertEqual(self.store.list_sources()[:2], [a, b])
