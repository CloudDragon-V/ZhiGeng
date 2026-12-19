"""Desktop 0.11 acceptance: real widgets, density, history, and removed routes."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QLineEdit
from zhigeng.store import Store
from zhigeng.engine import Engine
from zhigeng.ui import MainWindow, SourceDialog


def seed(store):
    rows = [dict(id=f"acceptance-{i:02d}", title=f"验收简报 {i+1}：阅读界面的具体变化与使用场景",
                 summary="这段仅用于版面验收的材料说明新闻的具体变化、受影响的人群和后续发展，方便检查标题和摘要在真实窗口内的排版。" * 5,
                 ai_summary="这段仅用于版面验收的材料说明新闻的具体变化、受影响的人群和后续发展，方便检查标题和摘要在真实窗口内的排版。" * 5,
                 source_id=1, source_name="测试来源", category="时事", saved=i % 4 == 0, read=False,
                 published_at="2026-11-30T08:00:00+08:00", fetched_at="2026-11-30T08:00:00+08:00",
                 content_scope="source_summary", url=f"https://example.org/qa/{i}") for i in range(18)]
    store.put_items(rows)
    store.save_digest(dict(id="acceptance-issue", title="独立测试简报", created_at="2026-11-30T08:00:00+08:00",
                           item_ids=[r["id"] for r in rows], status="ready", slot_key=""))
    return rows


class DesktopV011Acceptance(unittest.TestCase):
    evidence = []
    capture_dir = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zhigeng-v011-fixture-")
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"autostart": False, "schedule_enabled": False, "ai_enabled": False})
        self.store.set_ui_state("feed_view_mode", "newspaper")  # Legacy choice must migrate to the new default.
        self.store.set_ui_state("assistant_expanded", False)
        seed(self.store)
        self.keys = patch("zhigeng.ui.get_secret", return_value="")
        self.key_mock = self.keys.start()
        self.window = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.window._allow_system_changes = False
        self.window.show()
        self.settle()

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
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
        layout = self.window.feed_layout
        return [layout.itemAt(i).widget() for i in range(layout.count())
                if layout.itemAt(i).widget() is not None and layout.itemAt(i).widget().property("articleId")]

    def card(self, item_id):
        return next(c for c in self.cards() if c.property("articleId") == item_id)

    def test_real_widget_density_and_monotonic_zoom_matrix(self):
        self.assertEqual(self.window.view_mode.currentData(), "fitfive")
        for width, height in [(920, 650), (1280, 800), (1440, 900)]:
            for expanded in [False, True]:
                self.window.resize(width, height)
                self.window.set_assistant_visible(expanded)
                self.settle()
                previous = None
                for zoom in [70, 100, 130]:
                    with self.subTest(width=width, height=height, assistant=expanded, zoom=zoom):
                        self.window.set_reading_zoom(zoom)
                        self.window.feed_scroll.verticalScrollBar().setValue(0)
                        self.settle()
                        metric = self.window.feed_metrics()
                        self.assertEqual(metric["zoom"], zoom)
                        self.assertTrue(metric["fit_five"])
                        self.assertGreaterEqual(metric["fully_visible"], 5, metric)
                        first = metric["cards"][0]
                        self.assertTrue(first["summary"])
                        self.assertTrue(first["source"])
                        for card in metric["cards"]:
                            self.assertLessEqual(card["content_height"], card["height"], card)
                        if previous:
                            self.assertGreaterEqual(first["title_size"] + .01, previous["title_size"])
                            self.assertGreaterEqual(first["summary_size"] + .01, previous["summary_size"])
                        previous = first
                        record = dict(width=width, height=height, assistant=expanded, metrics=metric)
                        self.evidence.append(record)
                        if self.capture_dir and zoom == 100:
                            self.window.grab().save(str(self.capture_dir / f"desktop-{width}x{height}-assistant-{int(expanded)}.png"))

    def test_partial_source_banner_keeps_five_cards_and_readable_text(self):
        self.window.resize(920, 650)
        self.window.set_assistant_visible(True)
        digest = self.store.get_digest("acceptance-issue")
        digest["errors"] = [f"测试来源 {i} 暂时无法读取，已有文章仍可阅读。" * 8 for i in range(9)]
        digest["ai_status"] = "测试服务本次未能完成整理，已保留来源摘要。" * 8
        self.store.save_digest(digest)
        self.window.render_feed()
        self.settle()
        for zoom in [70, 100, 130]:
            with self.subTest(zoom=zoom):
                self.window.set_reading_zoom(zoom)
                self.window.feed_scroll.verticalScrollBar().setValue(0)
                self.settle()
                metric = self.window.feed_metrics()
                self.assertFalse(self.window.feed_banner.isHidden())
                self.assertFalse(self.window.feed_tools.isVisible())
                self.assertGreaterEqual(metric["fully_visible"], 5)
                self.assertGreaterEqual(metric["cards"][0]["title_size"], 12)
                for card in metric["cards"]:
                    self.assertLessEqual(card["content_height"], card["height"], card)
                self.evidence.append(dict(width=920, height=650, assistant=True, sourceBanner=True, metrics=metric))
        if self.capture_dir:
            self.window.grab().save(str(self.capture_dir / "desktop-920x650-source-banner.png"))

    def test_zoom_persists_without_changing_article_flags(self):
        before = {r["id"]: (r.get("read"), r.get("saved")) for r in self.store.list_items()}
        self.window.set_reading_zoom(115)
        self.settle()
        self.window.reload_all()
        self.settle()
        self.assertEqual(self.window.feed_metrics()["zoom"], 115)
        self.assertEqual(Store(Path(self.temp.name)).get_ui_state("feed_zoom"), 115)
        self.assertEqual(before, {r["id"]: (r.get("read"), r.get("saved")) for r in Store(Path(self.temp.name)).list_items()})

    def test_compact_card_actions_persist_and_delete_can_be_undone(self):
        item_id = "acceptance-01"
        menu = self.card(item_id).more_button.menu()
        save = next(action for action in menu.actions() if action.text() == "收藏")
        save.trigger()
        self.settle()
        self.assertTrue(self.store.get_item(item_id)["saved"])
        read = self.card(item_id).findChild(QAction, "toggleRead_" + item_id)
        self.assertIsNotNone(read)
        read.trigger()
        self.settle()
        self.assertTrue(self.store.get_item(item_id)["read"])
        delete = self.card(item_id).findChild(QAction, "deleteArticle_" + item_id)
        self.assertIsNotNone(delete)
        delete.trigger()
        self.settle()
        self.assertTrue(Store(Path(self.temp.name)).get_item(item_id)["dismissed"])
        self.assertNotIn(item_id, [c.property("articleId") for c in self.cards()])
        self.window.undo_delete_button.click()
        self.settle()
        restored = Store(Path(self.temp.name)).get_item(item_id)
        self.assertFalse(restored["dismissed"])
        self.assertTrue(restored["saved"])
        self.assertTrue(restored["read"])

    def test_read_then_return_preserves_original_card_order_and_offset(self):
        self.window.resize(1280, 800)
        self.window.set_assistant_visible(True)
        self.window.set_reading_zoom(100)
        self.settle()
        ids = [c.property("articleId") for c in self.cards()]
        selected = ids[7]
        bar = self.window.feed_scroll.verticalScrollBar()
        bar.setValue(self.card(selected).y() + 10)
        self.settle()
        before = self.card(selected).y() - bar.value()
        with patch.object(self.window, "fetch_article_summary") as fetch:
            self.window.open_article(selected)
            self.settle()
            self.assertIsNotNone(self.window._reader_dialog)
            self.window._step_reader(1)
            self.settle()
            self.window._close_reader()
            self.settle()
            fetch.assert_not_called()
        self.assertAlmostEqual(self.card(selected).y() - bar.value(), before, delta=4)
        self.assertTrue(self.store.get_item(selected)["read"])
        self.assertTrue(self.store.get_item(ids[8])["read"])
        self.assertEqual([c.property("articleId") for c in self.cards()], ids)

    def test_no_zhihu_ui_credentials_or_source_kinds(self):
        self.assertEqual(len(self.window.nav_buttons), 4)
        names = [x.text() for x in self.window.findChildren(QPushButton)]
        names += [x.text() for x in self.window.findChildren(QLabel)]
        names += [x.objectName() for x in self.window.findChildren(QLineEdit)]
        self.assertFalse(any("知乎" in s or "zhihu" in s.lower() for s in names), names)
        self.assertEqual(set(self.window.key_fields), {"openai", "deepseek"})
        self.assertFalse(any(c.args and c.args[0] == "zhihu" for c in self.key_mock.call_args_list))
        dialog = SourceDialog(parent=self.window)
        try:
            self.assertEqual({dialog.kind.itemData(i) for i in range(dialog.kind.count())}, {"rss", "bilibili", "github"})
        finally:
            dialog.deleteLater()
        self.assertNotIn("zhihu", json.dumps(self.window._assistant_context(), ensure_ascii=False).lower())


if __name__ == "__main__":
    unittest.main()
