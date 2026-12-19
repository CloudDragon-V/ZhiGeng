"""Read status is presentation only; explicit local shuffle is stable and paginated."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow


class StableFeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zhigeng-stable-feed-")
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"schedule_enabled": False, "autostart": False, "ai_enabled": False})
        self.store.set_ui_state("assistant_expanded", False)
        self.rows = [self.row(i) for i in range(75)]
        self.store.put_items(self.rows)
        self.store.save_digest({"id": "history", "status": "ready", "slot_key": "",
                                "created_at": "2026-11-30T08:00:00+08:00", "item_ids": [r["id"] for r in self.rows]})
        self.keys = patch("zhigeng.ui.get_secret", return_value="")
        self.keys.start()
        self.window = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.window._allow_system_changes = False
        self.window.resize(1180, 820)
        self.window.show()
        self.settle()

    def row(self, i):
        body = "测试文章介绍公交线路新增站点及换乘方式，说明居民可以在新站点换乘地铁，原来的运营时间保持不变。" * 3
        return {"id": f"stable-{i:03}", "title": f"阅读位置测试第{i}篇", "summary": body,
                "ai_summary": body, "content": body, "source_name": "本地测试", "source_id": 1,
                "category": "时事" if i % 2 else "个人发展", "url": "", "read": False,
                "fetched_at": "2026-11-30T08:00:00+08:00", "published_at": "2026-11-30T08:00:00+08:00"}

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        QTest.qWait(50)
        self.app.processEvents()
        self.keys.stop()
        self.temp.cleanup()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(70)
        deadline = time.monotonic() + 3
        while self.window._position_pending and time.monotonic() < deadline:
            QTest.qWait(10)
        self.app.processEvents()

    def cards(self):
        return [w for i in range(self.window.feed_layout.count())
                if (w := self.window.feed_layout.itemAt(i).widget()) is not None and w.property("articleId")]

    def ids(self):
        return [c.property("articleId") for c in self.cards()]

    def card(self, item_id):
        return next(c for c in self.cards() if c.property("articleId") == item_id)

    def offset(self, item_id):
        return self.card(item_id).y() - self.window.feed_scroll.verticalScrollBar().value()

    def test_store_shuffle_ranks_full_filtered_scope_before_pagination(self):
        for category in ("", "时事", "个人发展"):
            expected = self.store.list_brief_items(limit=200, category=category, shuffle_seed="fixed-seed")
            pages = [r for offset in range(0, len(expected), 13)
                     for r in self.store.list_brief_items(limit=13, offset=offset, category=category, shuffle_seed="fixed-seed")]
            self.assertEqual(pages, expected)
            self.assertEqual(len({r["id"] for r in pages}), len(expected))
            self.store.set_item_flags(expected[0]["id"], read=True, saved=True)
            self.assertEqual([r["id"] for r in self.store.list_brief_items(limit=200, category=category, shuffle_seed="fixed-seed")],
                             [r["id"] for r in expected])
        self.assertEqual([r["id"] for r in self.store.list_brief_items(limit=200)], [r["id"] for r in self.rows])

    def test_shuffle_button_is_local_persists_and_load_more_has_no_gaps(self):
        before = self.ids()
        with patch.object(self.window, "fetch_briefs") as refresh, patch.object(self.window.engine, "refresh") as engine:
            self.window.focus_refresh_button.click()
            self.settle()
            self.assertNotEqual(self.ids(), before)
            self.assertEqual(len(self.ids()), 60)
            seed = self.window._feed_shuffle_seed
            self.assertEqual(self.store.get_ui_state("feed_shuffle_seed_v015"), seed)
            first = self.ids()
            self.window.load_more_briefs()
            self.settle()
            self.assertEqual(self.ids()[:60], first)
            self.assertEqual(set(self.ids()), {r["id"] for r in self.rows})
            refresh.assert_not_called()
            engine.assert_not_called()
        restarted = MainWindow(Store(Path(self.temp.name)), Engine(self.store), auto_start=False)
        try:
            self.assertEqual(restarted._feed_shuffle_seed, seed)
            self.assertEqual([restarted.feed_layout.itemAt(i).widget().property("articleId")
                              for i in range(restarted.feed_layout.count())
                              if restarted.feed_layout.itemAt(i).widget() is not None
                              and restarted.feed_layout.itemAt(i).widget().property("articleId")], first)
        finally:
            restarted.timer.stop()
            restarted.tray.hide()
            restarted.deleteLater()
            self.app.processEvents()

    def test_opened_card_keeps_index_and_pixel_offset_in_all_layouts(self):
        for mode in ("fitfive", "single", "newspaper"):
            self.window.view_mode.setCurrentIndex(self.window.view_mode.findData(mode))
            self.settle()
            before_ids = self.ids()
            target = before_ids[8]
            self.window.feed_scroll.verticalScrollBar().setValue(self.card(target).y() + 12)
            self.settle()
            before_offset = self.offset(target)
            self.window.open_article(target)
            self.settle()
            self.window._reader_dialog.back_button.click()
            self.settle()
            self.assertEqual(self.ids(), before_ids)
            self.assertTrue(self.store.get_item(target)["read"])
            self.assertAlmostEqual(self.offset(target), before_offset, delta=3)

    def test_new_content_while_reading_top_card_returns_to_that_card(self):
        target = self.ids()[0]
        before = self.offset(target)
        self.window.open_article(target)
        self.settle()
        fresh = self.row(100)
        self.store.put_items([fresh])
        result = {"id": "new", "created_at": "2026-11-30T20:00:00+08:00", "item_ids": [fresh["id"]], "slot_key": "", "status": "ready"}
        self.store.save_digest(result)
        self.window._task_kind = "refresh"
        self.window._worker_done(result)
        self.settle()
        self.window._reader_dialog.back_button.click()
        self.settle()
        self.assertEqual(self.ids()[:2], [fresh["id"], target])
        self.assertAlmostEqual(self.offset(target), before, delta=3)

    def test_filter_and_edition_keep_seed_and_read_state_does_not_partition(self):
        self.window.focus_refresh_button.click()
        self.settle()
        seed = self.window._feed_shuffle_seed
        self.window.change_category("个人发展")
        self.settle()
        expected = [r["id"] for r in self.store.list_brief_items(limit=200, category="个人发展", shuffle_seed=seed)]
        self.assertEqual(self.ids(), expected)
        self.window.toggle_read(expected[0])
        self.settle()
        self.assertEqual(self.ids(), expected)
        self.assertFalse(any(w.objectName() == "sectionDivider" for w in self.window.feed_scroll.findChildren(type(self.window.feed_meta))))
        self.window.digest_combo.setCurrentIndex(self.window.digest_combo.findData("history"))
        self.settle()
        self.assertEqual(self.ids(), expected)
        self.assertEqual(self.window._feed_shuffle_seed, seed)


if __name__ == "__main__":
    unittest.main()
