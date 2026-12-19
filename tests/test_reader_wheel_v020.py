"""Real Qt wheel input: read to the end, then one deliberate gesture per article."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import ExitStack
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QFrame

from zhigeng.reader_view import ArticleReaderDialog, ReaderWheelState
from zhigeng import ai, credentials
from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow

SHORT = "这篇测试材料介绍软件把可复用的结果提前准备好，用户请求到来时可以直接取用。团队借此缩短等待时间，并把重复的计算集中到准备阶段完成。"
OLD_APPRAISAL = "一个日常购物产品案例：提速靠提前算好可复用的结果，而不是让大模型回答得更快。"


def wheel(widget, y=-120, *, x=0, pixel=False, phase=Qt.ScrollPhase.NoScrollPhase,
          modifiers=Qt.KeyboardModifier.NoModifier, stamp=0):
    point = widget.rect().center()
    event = QWheelEvent(QPointF(point), QPointF(widget.mapToGlobal(point)),
                        QPoint(x, y) if pixel else QPoint(), QPoint() if pixel else QPoint(x, y),
                        Qt.MouseButton.NoButton, modifiers, phase, False)
    if stamp:
        event.setTimestamp(stamp)
    QApplication.sendEvent(widget, event)
    QApplication.processEvents()
    return event


class ReaderWheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.now = 100.0
        self.state = ReaderWheelState(clock=lambda: self.now)
        self.dialogs = []
        self.reader = self.make_reader()
        self.next = Mock()
        self.reader.next_requested.connect(self.next)

    def make_reader(self, *, long=False, item_id="one"):
        item = {"id": item_id, "title": "本地轮转测试", "source_name": "测试材料",
                "ai_summary": "\n\n".join(f"第{index + 1}组测试记录：" + SHORT for index in range(80)) if long else SHORT,
                "summary": SHORT}
        if long:
            # A long cached summary must also have long source material now:
            # a short source is intentionally displayed in full by v0.22.
            item["article_content"] = item["ai_summary"]
        reader = ArticleReaderDialog(item, Mock(), wheel_state=self.state)
        reader.resize(900, 760)
        reader.set_navigation(next_title="下一条测试材料", position=1, total=3)
        reader.show()
        self.dialogs.append(reader)
        self.app.processEvents()
        QTest.qWait(15)
        return reader

    def tearDown(self):
        for reader in self.dialogs:
            reader.hide()
            reader.deleteLater()
        self.app.processEvents()

    def test_short_article_first_downward_notch_steps_once(self):
        self.assertEqual(self.reader.browser.verticalScrollBar().maximum(), 0)
        wheel(self.reader.browser.viewport(), -1200)
        self.next.assert_called_once()
        for _ in range(8):
            self.now += .04
            wheel(self.reader.browser.viewport(), -120)
        self.next.assert_called_once()

    def test_long_article_scrolls_and_requires_new_bottom_gesture(self):
        reader = self.make_reader(long=True)
        reader.next_requested.connect(self.next)
        bar = reader.browser.verticalScrollBar()
        self.assertGreater(bar.maximum(), 1000)
        wheel(reader.browser.viewport(), -120)
        self.assertGreater(bar.value(), 0)
        self.next.assert_not_called()
        bar.setValue(bar.maximum() - 10)
        self.now += .05
        wheel(reader.browser.viewport(), -1200)
        self.assertEqual(bar.value(), bar.maximum())
        self.next.assert_not_called()
        self.now += .05
        wheel(reader.browser.viewport(), -120)
        self.next.assert_not_called()
        self.now += .4
        wheel(reader.browser.viewport(), -120)
        self.next.assert_called_once()

    def test_guard_survives_reader_replacement_and_cooldown(self):
        wheel(self.reader.browser.viewport())
        reader = self.make_reader(item_id="two")
        second_next = Mock()
        reader.next_requested.connect(second_next)
        self.now += .1
        wheel(reader.browser.viewport(), -1200)
        second_next.assert_not_called()
        self.now += .35  # New burst, but still inside the switch cooldown.
        wheel(reader.browser.viewport())
        second_next.assert_not_called()
        self.now += .7
        wheel(reader.browser.viewport())
        second_next.assert_called_once()

    def test_trackpad_phase_and_momentum_cannot_chain_through_short_articles(self):
        wheel(self.reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollBegin)
        wheel(self.reader.browser.viewport(), -24, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.next.assert_not_called()
        wheel(self.reader.browser.viewport(), -24, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.next.assert_called_once()
        reader = self.make_reader(item_id="two")
        second_next = Mock()
        reader.next_requested.connect(second_next)
        self.now += 2
        wheel(reader.browser.viewport(), -150, pixel=True, phase=Qt.ScrollPhase.ScrollMomentum)
        wheel(reader.browser.viewport(), -150, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        second_next.assert_not_called()
        wheel(reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollEnd)
        wheel(reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollBegin)
        wheel(reader.browser.viewport(), -48, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        second_next.assert_called_once()

    def test_long_phased_gesture_cannot_leave_after_hitting_bottom(self):
        reader = self.make_reader(long=True)
        reader.next_requested.connect(self.next)
        bar = reader.browser.verticalScrollBar()
        wheel(reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollBegin)
        bar.setValue(bar.maximum())
        self.now += 2
        wheel(reader.browser.viewport(), -200, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.next.assert_not_called()
        wheel(reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollEnd)
        wheel(reader.browser.viewport(), -60, pixel=True, phase=Qt.ScrollPhase.ScrollBegin)
        self.next.assert_called_once()

    def test_tiny_delta_modifiers_horizontal_and_upward_wheel_do_not_step(self):
        for modifier in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier):
            wheel(self.reader.browser.viewport(), modifiers=modifier)
        wheel(self.reader.browser.viewport(), x=120, y=0)
        wheel(self.reader.browser.viewport(), x=60, y=-120)
        wheel(self.reader.browser.viewport(), y=120)
        self.next.assert_not_called()
        self.now += 1
        for _ in range(3):
            wheel(self.reader.browser.viewport(), y=-30)
        self.next.assert_not_called()
        wheel(self.reader.browser.viewport(), y=-30)
        self.next.assert_called_once()

    def test_native_timestamps_prevent_slow_rendering_from_splitting_one_burst(self):
        wheel(self.reader.browser.viewport(), stamp=1000)
        self.now += 2
        wheel(self.reader.browser.viewport(), stamp=1030)
        self.next.assert_called_once()
        self.now += 1
        wheel(self.reader.browser.viewport(), stamp=2000)
        self.assertEqual(self.next.call_count, 2)

    def test_blank_paper_uses_reading_scroll_but_buttons_and_directory_do_not(self):
        wheel(self.reader.next_button)
        self.reader.directory_button.click()
        wheel(self.reader.article_index)
        self.next.assert_not_called()
        wheel(self.reader.paper)
        self.next.assert_called_once()

    def test_last_article_stays_open_and_content_updates_never_navigate(self):
        self.reader.set_navigation(previous_title="上一篇", position=3, total=3)
        wheel(self.reader.browser.viewport(), -10000)
        self.now += 1
        wheel(self.reader.paper)
        self.reader.show_content(dict(self.reader._item, ai_summary=SHORT * 20))
        self.reader.browser.verticalScrollBar().setValue(self.reader.browser.verticalScrollBar().maximum())
        self.reader.resize(920, 770)
        self.app.processEvents()
        self.next.assert_not_called()

    def test_cached_appraisal_rendering_uses_cleaned_single_opinion_and_hides_empty_heading(self):
        self.reader.show_content(dict(self.reader._item, ai_appraisal=OLD_APPRAISAL))
        self.assertNotIn("AI 评议", self.reader.browser.toPlainText())
        self.reader.set_comments_expanded(True)
        text = self.reader.comments_panel.browser.toPlainText()
        self.assertIn("提速靠提前算好可复用的结果", text)
        self.assertNotIn("而不是", text)
        self.assertEqual(self.reader._item["ai_appraisal"], OLD_APPRAISAL)
        self.reader.show_content(dict(self.reader._item, ai_appraisal="这并不意味着所有用户都能受益。"))
        self.assertNotIn("AI 评议 ·", self.reader.comments_panel.browser.toPlainText())
        self.assertEqual(self.reader.comments_panel.count_label.text(), "0 条评论")
        self.assertIn(SHORT, self.reader.browser.toPlainText())


class ReaderWheelIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_real_queue_return_anchor_and_assistant_isolation(self):
        with ExitStack() as scope, tempfile.TemporaryDirectory(prefix="reader-wheel-") as temporary:
            scope.enter_context(patch("zhigeng.ui.get_secret", return_value=""))
            scope.enter_context(patch.object(credentials, "get_secret", return_value=""))
            transport = scope.enter_context(patch.object(ai, "urlopen", side_effect=AssertionError("Live AI blocked")))
            store = Store(Path(temporary))
            store.save_settings({"ai_enabled": False, "autostart": False, "schedule_enabled": False})
            rows = [dict(id=f"wheel-{index}", title=f"阅读测试 {index}", summary=SHORT, ai_summary=SHORT,
                         source_name="本地材料", category="时事", content_scope="source_summary", ai_appraisal=OLD_APPRAISAL,
                         fetched_at="2026-12-01T08:00:00+08:00", published_at="2026-12-01T08:00:00+08:00")
                    for index in range(14)]
            store.put_items(rows)
            store.save_digest(dict(id="wheel-issue", title="轮转测试", item_ids=[row["id"] for row in rows],
                                   status="ready", created_at="2026-12-01T08:00:00+08:00", slot_key=""))
            engine = Engine(store)
            engine.refresh = Mock()
            window = MainWindow(store, engine, auto_start=False)
            window._allow_system_changes = False
            window.resize(1180, 850)
            window.show()
            def settle():
                deadline = time.monotonic() + 2
                self.app.processEvents()
                while window._position_pending and time.monotonic() < deadline:
                    QTest.qWait(10)
                self.app.processEvents()
            def cards():
                return [window.feed_layout.itemAt(i).widget() for i in range(window.feed_layout.count())
                        if window.feed_layout.itemAt(i).widget() and window.feed_layout.itemAt(i).widget().property("articleId")]
            try:
                settle()
                empty_card = window.article_card(dict(rows[0], ai_appraisal="这并不意味着所有用户都能受益。"))
                self.assertFalse(empty_card.findChildren(QFrame, "articleOpinion"))
                empty_card.deleteLater()
                clean_card = window.article_card(rows[0])
                self.assertNotIn("而不是", "\n".join(label.text() for label in clean_card.findChildren(QLabel)))
                clean_card.deleteLater()
                window._assistant_task = {"action": {"type": "appraise"}, "session_id": "test-session"}
                with patch.object(window.assistant_panel, "complete_actions") as completion:
                    window._assistant_operation_done({"appraisal": OLD_APPRAISAL})
                    self.assertNotIn("而不是", completion.call_args.args[0][0])
                    window._assistant_operation_done({"appraisal": "这并不意味着所有用户都能受益。"})
                    self.assertNotIn("已保存", completion.call_args.args[0][0])
                window._assistant_task = None
                settle()
                initial = [card.property("articleId") for card in cards()]
                bar = window.feed_scroll.verticalScrollBar()
                bar.setValue(cards()[6].y() + 8)
                settle()
                anchor_id = initial[8]
                before = next(card for card in cards() if card.property("articleId") == anchor_id).y() - bar.value()
                window.open_article(initial[6])
                settle()
                first = window._reader_dialog
                self.assertNotIn("而不是", window._assistant_context()["selected_article"]["ai_appraisal"])
                self.assertEqual(store.get_item(initial[6])["ai_appraisal"], OLD_APPRAISAL)
                first.browser.verticalScrollBar().setValue(first.browser.verticalScrollBar().maximum())
                wheel(first.browser.viewport())
                settle()
                second = window._reader_dialog
                self.assertEqual(second.item_id, initial[7])
                self.assertIs(first.wheel_state, second.wheel_state)
                wheel(second.browser.viewport())
                self.assertIs(window._reader_dialog, second)
                window.set_assistant_visible(True)
                settle()
                wheel(window.assistant_panel.input.viewport(), -1200)
                self.assertIs(window._reader_dialog, second)
                window.set_assistant_visible(False)
                settle()
                second.back_button.click()
                settle()
                self.assertIsNone(window._reader_dialog)
                self.assertEqual([card.property("articleId") for card in cards()], initial)
                after = next(card for card in cards() if card.property("articleId") == anchor_id).y() - bar.value()
                self.assertAlmostEqual(after, before, delta=4)
                engine.refresh.assert_not_called()
                transport.assert_not_called()
            finally:
                window.timer.stop()
                window.tray.hide()
                window.hide()
                window.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
