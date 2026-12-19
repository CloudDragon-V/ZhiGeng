"""Native chat layout, persistence, and result cancellation without paid calls."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock

from PySide6.QtCore import Qt, QCoreApplication, QEvent
from PySide6.QtGui import QInputMethodEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from zhigeng.assistant_panel import AssistantPanel, ChatInput, _RUNNING, _safe_panel_error
from zhigeng.ai import AIError
from zhigeng.store import Store


class AssistantPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.context = {"selected_article": {"id": "item-a", "title": "测试文章"}, "settings": {"profile": "原偏好"}}
        self.panel = AssistantPanel(self.store, lambda: self.context)
        self.panel.service = Mock()
        self.panel.resize(420, 800)
        self.panel.show()
        QTest.qWait(30)

    def tearDown(self):
        self.wait_done()
        self.panel.hide()
        self.panel.deleteLater()
        QTest.qWait(15)
        self.temp.cleanup()

    def wait_done(self):
        deadline = time.monotonic() + 4
        while self.panel.busy and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertFalse(self.panel.busy, "request worker did not finish")
        QTest.qWait(20)

    def send(self, text="讨论一下这篇文章", result=None):
        self.panel.service.reply.return_value = result or {"reply": "这是文章的分析。", "actions": []}
        self.panel.input.setPlainText(text)
        self.panel.send_message()
        self.wait_done()

    def messages_text(self):
        return "\n".join(body.text() for role, body, widget in self.panel._message_widgets)

    def test_no_initial_api_call_and_model_and_composer_visible(self):
        self.panel.service.reply.assert_not_called()
        self.assertIn("OpenAI", self.panel.model_label.text())
        self.assertEqual(self.panel.minimumWidth(), 280)
        self.assertGreater(self.panel.input.mapTo(self.panel, self.panel.input.rect().topLeft()).y(), 600)
        self.assertTrue(self.panel.send_button.isVisible())

    def test_plain_messages_persist_and_reopen_last_session(self):
        literal = '<img src="https://example.org/tracker"> <b>不是标记</b>'
        self.send(result={"reply": literal, "actions": []})
        sid = self.panel.current_session_id
        self.assertIn(literal, self.messages_text())
        for role, body, widget in self.panel._message_widgets:
            self.assertEqual(body.textFormat(), Qt.TextFormat.PlainText)
        reopened = AssistantPanel(self.store, lambda: self.context)
        self.assertEqual(reopened.current_session_id, sid)
        self.assertIn(literal, "\n".join(body.text() for _, body, _ in reopened._message_widgets))
        reopened.deleteLater()
        QTest.qWait(10)

    def test_narrow_sidebar_keeps_composer_actions_and_full_context_accessible(self):
        title = "一篇关于机器人实际应用、AI 开发和个人成长的长标题" * 4
        self.panel.set_context({"id": "long-item", "title": title})
        self.panel.resize(280, 800)
        self.panel.complete_actions(["原偏好 → 新偏好；下一期生效。" * 20], undo_available=True)
        self.send(result={"reply": "可以先关注与你有关的变化。\n\n看懂一件事，再亲手试一次。", "actions": []})
        QTest.qWait(60)
        self.assertEqual(self.panel.width(), 280)
        self.assertIn(title, self.panel.context_label.accessibleName())
        self.assertEqual(self.panel.context_label.toolTip(), title)
        self.assertTrue(self.panel.context_label.text().endswith("…"))
        for child in (self.panel.session_combo, self.panel.new_chat_button,
                      self.panel.clear_context_button, self.panel.send_button, self.panel.input):
            position = child.mapTo(self.panel, child.rect().topLeft())
            self.assertGreaterEqual(position.x(), 0)
            self.assertLessEqual(position.x() + child.width(), self.panel.width())
        self.assertGreater(self.panel.composer.y(), self.panel.scroll.y())
        self.assertLessEqual(self.panel.scroll.horizontalScrollBar().maximum(), 0)

    def test_destroyed_chat_cancels_queued_scroll_callbacks(self):
        reopened = AssistantPanel(self.store, lambda: self.context)
        destroyed = []
        reopened.destroyed.connect(lambda *_: destroyed.append(True))
        reopened._append_message("assistant", "用于检验窗口关闭后的延迟滚动。")
        reopened._follow_bottom()
        reopened.deleteLater()
        QCoreApplication.sendPostedEvents(reopened, QEvent.Type.DeferredDelete)
        self.assertTrue(destroyed)
        QTest.qWait(30)

    def test_user_bubble_resizes_with_panel_without_losing_plain_message(self):
        self.panel._append_message("user", "这对我有什么用？")
        self.panel._append_message("assistant", "先选一个真实任务，再用自己的资料试一次。" * 15)
        for width in (280, 500, 320):
            self.panel.resize(width, 800)
            QTest.qWait(40)
            viewport = self.panel.scroll.viewport().width()
            for role, frame in self.panel._message_frames:
                self.assertLessEqual(frame.width(), viewport)
            user_frame = self.panel._message_frames[0][1]
            self.assertLess(user_frame.width(), viewport * .9)
        self.assertIn("这对我有什么用？", self.messages_text())

    def test_history_excludes_current_input_and_plan_has_frozen_context(self):
        sid = self.panel.current_session_id
        self.store.add_assistant_message(sid, "user", "之前的话")
        self.store.add_assistant_message(sid, "assistant", "之前的回复")
        self.store.add_assistant_message(sid, "system", "已保存偏好")
        release = threading.Event()
        seen = Mock()
        self.panel.plan_ready.connect(seen)
        self.panel.service.reply.side_effect = lambda *args, **kwargs: (release.wait(2), {"reply": "拟调整。", "actions": [{"type": "refresh"}]})[1]
        self.panel.input.setPlainText("刷新简报")
        self.panel.send_message()
        self.context["selected_article"]["id"] = "item-b"
        release.set()
        self.wait_done()
        request = self.panel.service.reply.call_args
        self.assertEqual([r["content"] for r in request.kwargs["history"]], ["之前的话", "之前的回复", "已保存偏好"])
        payload = seen.call_args.args[0]
        self.assertEqual(payload["context"]["selected_article"]["id"], "item-a")
        self.assertEqual(payload["session_id"], sid)
        self.assertEqual(payload["user_text"], "刷新简报")
        self.assertEqual(payload["result"]["actions"], [{"type": "refresh"}])

    def test_collapse_keeps_draft_history_and_context(self):
        self.send()
        self.panel.input.setPlainText("还没发送的追问")
        self.panel.set_context(self.context["selected_article"])
        collapse = Mock(side_effect=self.panel.hide)
        self.panel.collapse_requested.connect(collapse)
        self.panel.collapse_button.click()
        self.assertFalse(self.panel.isVisible())
        self.panel.show()
        self.assertEqual(self.panel.input.toPlainText(), "还没发送的追问")
        self.assertEqual(self.panel.context_item["id"], "item-a")
        self.assertIn("这是文章的分析", self.messages_text())
        collapse.assert_called_once()

    def test_stop_discards_response_and_all_actions_while_waiting_thread_finish(self):
        release = threading.Event()
        plan = Mock()
        self.panel.plan_ready.connect(plan)
        self.panel.service.reply.side_effect = lambda *args, **kwargs: (release.wait(2), {"reply": "此回复必须丢弃", "actions": [{"type": "refresh"}]})[1]
        self.panel.input.setPlainText("刷新简报")
        self.panel.send_message()
        self.panel.stop_generation()
        self.assertTrue(self.panel.busy)
        self.assertFalse(self.panel.stop_button.isEnabled())
        release.set()
        self.wait_done()
        plan.assert_not_called()
        self.assertNotIn("此回复必须丢弃", self.messages_text())
        self.assertIn("已停止本次回复", self.messages_text())
        self.assertFalse(_RUNNING)

    def test_busy_signal_false_after_worker_cleanup_and_errors_hide_secrets(self):
        observations = []
        self.panel.busy_changed.connect(lambda busy: observations.append((busy, self.panel._worker)))
        self.panel.service.reply.side_effect = RuntimeError("Authorization: sk-private-example-secret")
        self.panel.input.setPlainText("问一句")
        self.panel.send_message()
        self.wait_done()
        self.assertEqual([busy for busy, _ in observations], [True, False])
        self.assertIsNone(observations[-1][1])
        self.assertNotIn("sk-private", self.panel.status.text() + self.messages_text())

    def test_new_chat_and_old_draft_are_independent_and_late_results_go_to_origin(self):
        first = self.panel.current_session_id
        self.panel.input.setPlainText("旧会话草稿")
        self.panel.new_chat()
        second = self.panel.current_session_id
        self.assertNotEqual(first, second)
        self.assertEqual(self.panel.input.toPlainText(), "")
        self.panel.complete_actions(["旧会话刷新已完成"], session_id=first, undo_available=True)
        self.assertNotIn("旧会话刷新已完成", self.messages_text())
        self.assertFalse(self.panel.undo_button.isVisible())
        self.panel.session_combo.setCurrentIndex(self.panel.session_combo.findData(first))
        self.assertEqual(self.panel.input.toPlainText(), "旧会话草稿")
        self.assertIn("旧会话刷新已完成", self.messages_text())
        self.assertTrue(self.panel.undo_button.isVisible())
        undo = Mock()
        self.panel.undo_requested.connect(undo)
        self.panel.undo_button.click()
        undo.assert_called_once_with(first)

    def test_existing_scroll_position_does_not_jump_for_background_result(self):
        for index in range(18):
            self.panel.complete_actions([f"操作 {index} 的结果。" * 12])
        QTest.qWait(80)
        bar = self.panel.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 400)
        bar.setValue(70)
        before = bar.value()
        self.panel.complete_actions(["后台刷新已完成。" * 30])
        QTest.qWait(80)
        self.assertAlmostEqual(bar.value(), before, delta=2)
        bar.setValue(bar.maximum())
        self.panel.complete_actions(["新的操作结果。" * 25])
        QTest.qWait(80)
        self.assertLessEqual(bar.maximum() - bar.value(), 3)

    def test_empty_or_oversized_input_never_calls_api_or_persists(self):
        for text in ("  ", "字" * 4001):
            self.panel.input.setPlainText(text)
            self.panel.send_message()
        self.panel.service.reply.assert_not_called()
        self.assertEqual(self.store.list_assistant_messages(self.panel.current_session_id), [])

    def test_context_clear_and_copy_reply(self):
        self.panel.set_context(self.context["selected_article"])
        cleared = Mock()
        self.panel.context_cleared.connect(cleared)
        self.panel.clear_context_button.click()
        cleared.assert_called_once()
        self.assertIsNone(self.panel.context_item)
        self.send(result={"reply": "可以复制的分析", "actions": []})
        copy_button = next(b for b in self.panel.findChildren(QPushButton) if b.text() == "复制")
        copy_button.click()
        self.assertEqual(self.app.clipboard().text(), "可以复制的分析")

    def test_enter_shift_enter_ctrl_enter_and_ime_do_not_accidentally_send(self):
        editor = ChatInput()
        count = Mock()
        editor.submitted.connect(count)
        editor.setPlainText("草稿")
        QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.assertIn("\n", editor.toPlainText())
        count.assert_not_called()
        QTest.keyClick(editor, Qt.Key.Key_Return)
        QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(count.call_count, 2)
        editor.inputMethodEvent(QInputMethodEvent("拼音输入", []))
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(count.call_count, 2)
        commit = QInputMethodEvent()
        commit.setCommitString("汉字")
        editor.inputMethodEvent(commit)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(count.call_count, 2)
        QTest.qWait(10)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(count.call_count, 3)
        editor.deleteLater()

    def test_storage_failure_prevents_emitting_actions(self):
        original = self.store.add_assistant_message
        def add(session_id, role, content):
            if role == "assistant":
                raise OSError("disk error")
            return original(session_id, role, content)
        self.store.add_assistant_message = add
        plan = Mock()
        self.panel.plan_ready.connect(plan)
        self.send(result={"reply": "拟刷新", "actions": [{"type": "refresh"}]})
        plan.assert_not_called()
        self.assertIn("未能保存", self.panel.status.text())

    def test_known_validation_errors_stay_actionable_without_echoing_secrets(self):
        for message in ("助手引用了未知文章", "当前消息未指定这个信息来源", "每期简报数量应为3—20条", "早报时间应早于晚报时间"):
            self.assertEqual(_safe_panel_error(AIError(message)), message)
        for error in (AIError("助手引用了未知文章 sk-private-secret"), RuntimeError("Authorization Bearer sk-private-secret")):
            self.assertNotIn("sk-private", _safe_panel_error(error))

    def test_long_action_record_is_compact_but_persists_and_expands_full_plain_text(self):
        before = "原偏好中的完整兴趣和背景。" * 40
        after = "调整后的完整兴趣和背景。" * 40 + '<img src="https://example.org/tracker">'
        record = "阅读偏好：" + before + " → " + after + "\n晚报时间：20:00 → 21:00"
        record += "\n" + "\n".join(f"信息源 {index}：已暂停" for index in range(6))
        self.panel.complete_actions([record])
        saved = self.store.list_assistant_messages(self.panel.current_session_id)[-1]
        self.assertEqual(saved["content"], record)
        body = self.panel._message_widgets[-1][1]
        self.assertLessEqual(len(body.text().splitlines()), 6)
        self.assertTrue(all(len(line) <= 80 for line in body.text().splitlines()))
        self.assertIn("晚报时间：20:00 → 21:00", body.text())
        expand = next(b for b in self.panel.findChildren(QPushButton) if b.text() == "展开完整记录")
        expand.click()
        self.assertEqual(body.text(), record)
        self.assertEqual(body.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(expand.text(), "收起")
        expand.click()
        self.assertLess(len(body.text()), len(record))
        self.assertEqual(expand.text(), "展开完整记录")
        self.assertEqual(self.store.list_assistant_messages(self.panel.current_session_id)[-1]["content"], record)


if __name__ == "__main__":
    unittest.main()
