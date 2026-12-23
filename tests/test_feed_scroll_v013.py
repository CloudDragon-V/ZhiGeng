"""Actual Qt wheel gestures, worker lifetimes and persistent reading history."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow


class FeedScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"autostart": False, "schedule_enabled": False, "close_to_tray": False})
        self.engine = Engine(self.store)
        self.engine.refresh = Mock(return_value={"status":"ready", "item_ids":[]})
        self.keys = patch("zhigeng.ui.get_secret", return_value="")
        self.keys.start()
        self.window = MainWindow(self.store, self.engine, auto_start=False)
        self.window.resize(1180, 820)
        self.window.show()
        self.releases = []
        self.settle()

    def tearDown(self):
        for release in self.releases:
            release.set()
        if self.window.worker:
            self.window.worker.wait(5000)
        self.settle()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        self.settle()
        self.keys.stop()
        self.temp.cleanup()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(35)
        self.app.processEvents()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate())
        self.settle()

    def test_restore_is_cancelled_when_the_scroll_area_is_destroyed(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QScrollArea
        from shiboken6 import delete

        for destroy in (False, True):
            area = QScrollArea()
            target = SimpleNamespace(feed_scroll=area, feed_layout=object(),
                                     _position_generation={}, _position_pending={})
            with patch("zhigeng.ui.restore_position") as restore:
                MainWindow._restore_view(target, "feed", object())
                if destroy:
                    delete(area)
                self.settle()
                self.assertEqual(restore.call_count, 0 if destroy else 2)
            if not destroy:
                delete(area)

    def seed(self, count=12, prefix="old", date="2026-11-29T08:00:00+08:00"):
        rows = [{"id": f"{prefix}-{i:03}", "title": f"{prefix} 阅读内容 {i+1}",
                 "summary": "本地测试正文，检查向下滚动、阅读位置和简报追加。"*12,
                 "source_name":"测试来源", "category":"时事", "saved":True,
                 "published_at":date,"fetched_at":date} for i in range(count)]
        self.store.put_items(rows)
        issue = {"id":prefix,"title":prefix,"item_ids":[r["id"] for r in rows],
                 "created_at":date,"status":"ready","slot_key":""}
        self.store.save_digest(issue)
        self.window.render_digest_choices()
        self.window.render_feed()
        self.settle()
        return issue

    def add_new(self, count=10):
        rows = [{"id":f"new-{i:03}", "title":f"新的阅读材料 {i}",
                 "summary":"新来源内容，不替换历史简报。"*15,"source_name":"新增测试", "category":"时事",
                 "fetched_at":"2026-11-30T08:00:00+08:00"} for i in range(count)]
        self.store.put_items(rows)
        issue = {"id":"new-issue","title":"新一期","created_at":"2026-11-30T08:00:00+08:00",
                 "status":"ready","slot_key":"","item_ids":[r["id"] for r in rows]}
        self.store.save_digest(issue)
        return issue

    def wheel(self, y=-120, *, area=None, settle=True, pixel=False):
        area = area or self.window.feed_scroll
        viewport = area.viewport()
        point = viewport.rect().center()
        event = QWheelEvent(QPointF(point), QPointF(viewport.mapToGlobal(point)),
                            QPoint(0,y) if pixel else QPoint(), QPoint() if pixel else QPoint(0,y),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)
        if settle:
            self.settle()

    def bottom(self):
        self.window.feed_scroll.verticalScrollBar().setValue(self.window.feed_scroll.verticalScrollBar().maximum())
        self.settle()

    def test_default_ten_and_programmatic_bottom_resize_render_never_fetch(self):
        self.seed(12)
        self.assertEqual(self.window.max_items.value(),10)
        self.bottom()
        self.window.resize(1200,840)
        self.window.render_feed()
        self.settle()
        self.engine.refresh.assert_not_called()

    def test_near_bottom_loads_local_history_before_network_and_preserves_sequence(self):
        self.seed(85)
        self.bottom()
        old_value = self.window.feed_scroll.verticalScrollBar().value()
        self.wheel()
        self.assertEqual(self.window._feed_limit,120)
        self.engine.refresh.assert_not_called()
        self.assertAlmostEqual(self.window.feed_scroll.verticalScrollBar().value(), old_value, delta=4)
        cards = self.window.feed_metrics()["cards"]
        self.assertEqual([r["id"] for r in cards], [f"old-{i:03}" for i in range(85)])

    def test_upward_midpage_and_cancelled_downward_wheels_never_fetch(self):
        self.seed(12)
        self.wheel()
        self.engine.refresh.assert_not_called()
        self.bottom()
        self.wheel(120)
        self.engine.refresh.assert_not_called()
        self.bottom()
        self.wheel(-120,settle=False)
        self.wheel(120,settle=False)
        self.settle()
        self.engine.refresh.assert_not_called()

    def test_empty_feed_and_short_feed_accept_downward_pixel_wheel(self):
        self.wheel(-35,pixel=True)
        self.wait_for(lambda:not self.window.busy)
        self.engine.refresh.assert_called_once()
        self.assertTrue(self.engine.refresh.call_args.kwargs["only_new"])
        self.assertEqual(self.window.focus_fetch_button.property("feedbackState"), "success")
        self.assertFalse(self.window.statusBar().currentMessage())
        self.assertEqual(self.store.list_items(), [])
        self.assertGreater(self.window._feed_auto_after - time.monotonic(), 55)
        self.seed(2)
        self.window._feed_auto_after=0
        self.window._feed_last_wheel-=1
        self.wheel(-35,pixel=True)
        self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.engine.refresh.call_count,2)

    def test_only_one_request_per_burst_and_no_new_cooldown_can_be_bypassed_manually(self):
        self.seed(6)
        self.bottom()
        self.wheel()
        self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.engine.refresh.call_count,1)
        self.assertGreater(self.window._feed_auto_after-time.monotonic(),55)
        for _ in range(10):
            self.wheel(settle=False)
        self.settle()
        self.assertEqual(self.engine.refresh.call_count,1)
        self.window._feed_auto_after=0
        self.wheel()
        self.assertEqual(self.engine.refresh.call_count,1, "same burst must stay suppressed after cooldown")
        self.window.fetch_briefs()
        self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.engine.refresh.call_count,2)
        self.assertNotIn("only_new",self.engine.refresh.call_args.kwargs)

    def test_new_gesture_after_cooldown_can_check_again(self):
        self.seed(6)
        self.bottom()
        self.wheel()
        self.wait_for(lambda:not self.window.busy)
        self.window._feed_auto_after=0
        self.window._feed_last_wheel-=1
        self.wheel()
        self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.engine.refresh.call_count,2)

    def test_reading_filters_saved_and_assistant_do_not_start_network(self):
        self.seed(12)
        self.window.change_category("时事"); self.settle(); self.bottom(); self.wheel()
        self.engine.refresh.assert_not_called()
        self.window.change_category("全部")
        self.window.digest_combo.setCurrentIndex(self.window.digest_combo.findData("old"))
        self.settle(); self.bottom(); self.wheel()
        self.engine.refresh.assert_not_called()
        self.window.navigate(1); self.settle()
        self.wheel(area=self.window.saved_scroll)
        self.engine.refresh.assert_not_called()
        self.window.open_article("old-000"); self.settle()
        self.wheel(area=self.window._reader_dialog.browser)
        self.wheel(area=self.window.assistant_panel.scroll)
        self.engine.refresh.assert_not_called()

    def test_active_worker_and_assistant_generation_block_scroll_requests(self):
        self.seed(6); self.bottom()
        self.window._set_busy(True); self.wheel()
        self.engine.refresh.assert_not_called()
        self.window._set_busy(False)
        self.window.assistant_panel.busy=True; self.wheel()
        self.engine.refresh.assert_not_called()
        self.window.assistant_panel.busy=False

    def test_new_content_appears_when_reader_waited_at_end_history_and_flags_preserved(self):
        old = self.seed(12)
        self.store.set_item_flags("old-000",read=True,saved=True)
        self.window.render_feed(); self.settle()
        old_item=self.store.get_item("old-000")
        self.engine.refresh.side_effect=lambda **kwargs:self.add_new()
        self.bottom(); self.wheel()
        self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.window.feed_scroll.verticalScrollBar().value(),0)
        self.assertEqual(self.window.feed_metrics()["cards"][0]["id"],"new-000")
        self.assertEqual(self.store.get_item("old-000"),old_item)
        self.assertEqual(self.store.get_digest("old"),old)
        self.assertEqual(self.store.count_brief_items(),22)
        self.assertFalse(self.window.feed_new_button.isVisible())

    def test_upward_input_while_fetching_preserves_position_and_shows_new_button(self):
        self.seed(16)
        release=threading.Event(); self.releases.append(release)
        def delayed(**kwargs):
            release.wait(4)
            return self.add_new()
        self.engine.refresh.side_effect=delayed
        self.bottom(); self.wheel()
        self.assertTrue(self.window.busy)
        self.wheel(240)
        # Existing visible card keeps its offset after ten articles are inserted before it.
        before=self.window._capture_view("feed")
        release.set(); self.wait_for(lambda:not self.window.busy)
        self.assertTrue(self.window.feed_new_button.isVisible())
        self.assertGreater(self.window.feed_scroll.verticalScrollBar().value(),0)
        visible={r["id"]:r["top"] for r in self.window.feed_metrics()["cards"]}
        self.assertAlmostEqual(visible[before.anchors[0].article_id], before.anchors[0].offset,delta=4)
        self.window.feed_new_button.click(); self.settle()
        self.assertEqual(self.window.feed_scroll.verticalScrollBar().value(),0)
        self.assertFalse(self.window.feed_new_button.isVisible())

    def test_downward_inertia_during_fetch_keeps_continuation_and_never_queues_another_fetch(self):
        self.seed(12)
        release=threading.Event(); self.releases.append(release)
        def delayed(**kwargs):
            release.wait(4)
            return self.add_new()
        self.engine.refresh.side_effect=delayed
        self.bottom(); self.wheel()
        self.assertTrue(self.window.busy)
        for _ in range(12):
            self.wheel(-25,pixel=True,settle=False)
        self.settle()
        release.set(); self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.window.feed_scroll.verticalScrollBar().value(),0)
        self.assertFalse(self.window.feed_new_button.isVisible())
        self.engine.refresh.assert_called_once()

    def test_filter_change_during_fetch_is_preserved_and_old_queued_wheel_cannot_follow_navigation(self):
        self.seed(12); self.bottom()
        self.wheel(settle=False)
        self.window.navigate(1); self.window.navigate(0)
        self.settle()
        self.engine.refresh.assert_not_called()
        release=threading.Event(); self.releases.append(release)
        def delayed(**kwargs):
            release.wait(4)
            return self.add_new()
        self.engine.refresh.side_effect=delayed
        self.bottom(); self.wheel()
        self.window.digest_combo.setCurrentIndex(self.window.digest_combo.findData("old"))
        self.settle()
        release.set(); self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.window.selected_digest_id,"old")
        self.assertTrue(self.window.feed_new_button.isVisible())
        self.assertNotIn("new-000",[row["id"] for row in self.window.feed_metrics()["cards"]])

    def test_opening_article_while_fetching_never_closes_or_replaces_reader(self):
        self.seed(12)
        release=threading.Event(); self.releases.append(release)
        def delayed(**kwargs):
            release.wait(4)
            return self.add_new()
        self.engine.refresh.side_effect=delayed
        self.bottom(); self.wheel()
        self.window.open_article("old-001"); self.settle()
        reader=self.window._reader_dialog
        release.set(); self.wait_for(lambda:not self.window.busy)
        self.assertIs(self.window.stack.currentWidget(),reader)
        self.assertTrue(self.window.feed_new_button.isVisible())

    def test_failure_does_not_jump_or_loop_and_new_gesture_waits_for_cooldown(self):
        self.seed(12); self.bottom()
        before=self.window.feed_scroll.verticalScrollBar().value()
        self.engine.refresh.side_effect=RuntimeError("测试网络暂不可用")
        self.wheel(); self.wait_for(lambda:not self.window.busy)
        self.assertEqual(self.window.feed_scroll.verticalScrollBar().value(),before)
        self.assertIn("暂未完成",self.window.statusBar().currentMessage())
        self.window._feed_last_wheel-=1
        self.wheel(); self.settle()
        self.engine.refresh.assert_called_once()
        self.assertGreater(self.window._feed_auto_after-time.monotonic(),55)


if __name__ == "__main__":
    unittest.main()
