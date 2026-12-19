"""Real Qt streaming lifecycle, plus service-to-SSE-to-window acceptance.

Run with QT_QPA_PLATFORM=windows for native evidence. All requests and secrets
are isolated: only deterministic SSE bytes are supplied, never paid APIs.
"""
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from zhigeng.assistant_panel import AssistantPanel, _RUNNING as PANEL_RUNNING
from zhigeng.engine import Engine
from zhigeng.store import Store


def _event(value):
    return ("data: " + (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)) + "\n\n").encode("utf-8")


class GatedSSE:
    """Read the first event, then block the terminal event in a real QThread."""
    def __init__(self, provider, payload, first_text, release):
        self.release = release
        self.blocked = threading.Event()
        full = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        prefix = '{"reply":"' + first_text
        assert full.startswith(prefix)
        if provider == "openai":
            first = _event({"type": "response.output_text.delta", "delta": prefix, "output_index": 0, "content_index": 0})
            tail = _event({"type": "response.output_text.delta", "delta": full[len(prefix):], "output_index": 0, "content_index": 0})
            tail += _event({"type": "response.completed", "response": {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": full}]}], "usage": {"total_tokens": 80}}})
        else:
            first = _event({"choices": [{"index": 0, "delta": {"content": prefix}, "finish_reason": None}]})
            tail = _event({"choices": [{"index": 0, "delta": {"content": full[len(prefix):]}, "finish_reason": None}]})
            tail += _event({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"total_tokens": 80}})
            tail += _event("[DONE]")
        self.first = io.BytesIO(first)
        self.tail = io.BytesIO(tail)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.first.close()
        self.tail.close()

    def readline(self, size=-1):
        line = self.first.readline(size)
        if line:
            return line
        self.blocked.set()
        if not self.release.wait(8):
            raise TimeoutError("test gate was not released")
        return self.tail.readline(size)


class ChatStreamingUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.evidence = []

    @classmethod
    def tearDownClass(cls):
        if cls.app.platformName() == "windows":
            destination = Path(__file__).resolve().parents[1] / "artifacts" / "desktop-v025"
            destination.mkdir(parents=True, exist_ok=True)
            (destination / "native-stream-acceptance.json").write_text(json.dumps({
                "platform": cls.app.platformName(), "network": "isolated gated SSE fixtures",
                "credentials": "mocked; isolated namespace", "checks": cls.evidence,
            }, ensure_ascii=False, indent=2), encoding="utf-8")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.patches = [
            patch("zhigeng.credentials.PREFIX", "ZhiGeng-Streaming-Test-" + uuid.uuid4().hex + "/"),
            patch("zhigeng.credentials.get_secret", return_value="fixture-key-never-network"),
            patch("zhigeng.ai.urlopen", side_effect=AssertionError("unmocked AI network is forbidden")),
        ]
        for mocked in self.patches:
            mocked.start()
        self.windows = []
        self.gates = []

    def tearDown(self):
        for gate in self.gates:
            gate.set()
        for window in self.windows:
            self.wait_until(lambda: not window.busy)
            window.hide()
            window.deleteLater()
        QTest.qWait(25)
        for mocked in reversed(self.patches):
            mocked.stop()
        self.temp.cleanup()
        self.assertFalse(PANEL_RUNNING)

    def wait_until(self, predicate, timeout=4):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate(), "streaming window did not reach expected state")

    def panel(self, mock=True):
        panel = AssistantPanel(self.store, lambda: {})
        if mock:
            panel.service = Mock()
        panel.resize(460, 820)
        panel.show()
        self.windows.append(panel)
        QTest.qWait(35)
        return panel


    def gate(self):
        gate = threading.Event()
        self.gates.append(gate)
        return gate

    def submit(self, window, text="解释一下这条消息"):
        window.input.setPlainText(text)
        window.send_message()

    def panel_text(self, panel):
        return "\n".join(body.text() for _, body, _ in panel._message_widgets)

    def test_sidebar_first_text_before_completion_and_same_bubble_and_copy(self):
        panel = self.panel()
        gate = self.gate()
        plans = Mock()
        panel.plan_ready.connect(plans)
        def reply(*_, on_text, **__):
            on_text("先到的一句话。")
            gate.wait(5)
            on_text("先到的一句话。\n随后到来的说明。")
            return {"reply": "先到的一句话。\n随后到来的说明。", "actions": []}
        panel.service.reply.side_effect = reply
        self.submit(panel)
        self.assertIn("解释一下这条消息", self.panel_text(panel))
        self.wait_until(lambda: "先到的一句话" in self.panel_text(panel))
        bubble = panel._stream_body
        self.assertTrue(panel.busy)
        self.assertEqual([row["role"] for row in self.store.list_assistant_messages(panel.current_session_id)], ["user"])
        plans.assert_not_called()
        gate.set()
        self.wait_until(lambda: not panel.busy)
        self.assertIs(panel._stream_body, bubble)
        self.assertEqual(bubble.property("streamState"), "complete")
        self.assertEqual(sum(role == "assistant" for role, _, _ in panel._message_widgets), 1)
        copy = next(button for button in panel.findChildren(QPushButton) if button.text() == "复制")
        copy.click()
        self.assertEqual(self.app.clipboard().text(), bubble.text())
        plans.assert_called_once()

    def test_sidebar_partial_failure_is_visible_not_completed_or_actionable(self):
        panel = self.panel()
        gate = self.gate()
        plans = Mock()
        panel.plan_ready.connect(plans)
        def reply(*_, on_text, **__):
            on_text("这部分文字已经到达。")
            gate.wait(5)
            raise OSError("private request credential must stay hidden")
        panel.service.reply.side_effect = reply
        self.submit(panel)
        self.wait_until(lambda: "这部分文字" in self.panel_text(panel))
        gate.set()
        self.wait_until(lambda: not panel.busy)
        self.assertIn("这部分文字已经到达。", panel._stream_body.text())
        self.assertIn("回复中断", panel._stream_body.text())
        self.assertEqual(panel._stream_body.property("streamState"), "interrupted")
        self.assertFalse(any(row["role"] == "assistant" for row in self.store.list_assistant_messages(panel.current_session_id)))
        self.assertNotIn("credential", self.panel_text(panel) + panel.status.text())
        plans.assert_not_called()

    def test_sidebar_session_change_cannot_receive_other_session_chunks(self):
        panel = self.panel()
        first = panel.current_session_id
        gate = self.gate()
        def reply(*_, on_text, **__):
            on_text("原会话首段")
            gate.wait(5)
            on_text("原会话首段和后半段")
            return {"reply": "原会话首段和后半段", "actions": []}
        panel.service.reply.side_effect = reply
        self.submit(panel)
        self.wait_until(lambda: "原会话首段" in self.panel_text(panel))
        second = self.store.create_assistant_session()["id"]
        # Exercise forced navigation too: ordinary controls are disabled while busy.
        panel.current_session_id = second
        panel._load_session()
        gate.set()
        self.wait_until(lambda: not panel.busy)
        self.assertNotIn("原会话", self.panel_text(panel))
        self.assertEqual(self.store.list_assistant_messages(second), [])
        self.assertEqual(self.store.list_assistant_messages(first)[-1]["content"], "原会话首段和后半段")

    def test_sidebar_stream_does_not_pull_reader_away_from_history(self):
        panel = self.panel()
        for index in range(15):
            panel._append_message("assistant", f"历史消息 {index}。" * 25)
        first = self.gate()
        final = self.gate()
        def reply(*_, on_text, **__):
            on_text("新消息首段。")
            first.wait(5)
            on_text("新消息首段。" + "后续说明。" * 90)
            final.wait(5)
            return {"reply": "新消息首段。" + "后续说明。" * 90, "actions": []}
        panel.service.reply.side_effect = reply
        self.submit(panel)
        self.wait_until(lambda: "新消息首段" in self.panel_text(panel))
        QTest.qWait(60)
        bar = panel.scroll.verticalScrollBar()
        self.assertLessEqual(bar.maximum() - bar.value(), 4)
        panel._scroll_interrupted()
        bar.setValue(90)
        before = bar.value()
        first.set()
        self.wait_until(lambda: "后续说明" in panel._stream_body.text())
        QTest.qWait(60)
        self.assertAlmostEqual(bar.value(), before, delta=2)
        final.set()
        self.wait_until(lambda: not panel.busy)
        QTest.qWait(30)
        self.assertAlmostEqual(bar.value(), before, delta=2)

    def test_stopped_sidebar_keeps_partial_and_ignores_late_text_and_actions(self):
        panel = self.panel()
        gate = self.gate()
        plans = Mock()
        panel.plan_ready.connect(plans)
        def reply(*_, on_text, **__):
            on_text("停止前的内容")
            gate.wait(5)
            on_text("停止后的内容不能显示")
            return {"reply": "停止后的内容不能显示", "actions": [{"type": "refresh"}]}
        panel.service.reply.side_effect = reply
        self.submit(panel)
        self.wait_until(lambda: "停止前" in self.panel_text(panel))
        panel.stop_generation()
        gate.set()
        self.wait_until(lambda: not panel.busy)
        self.assertIn("停止前的内容", self.panel_text(panel))
        self.assertNotIn("停止后的内容", self.panel_text(panel))
        self.assertIn("已停止，未保存", self.panel_text(panel))
        plans.assert_not_called()
        self.assertFalse(any(row["role"] == "assistant" for row in self.store.list_assistant_messages(panel.current_session_id)))

    def _service_sse_acceptance(self, provider):
        kind = "sidebar"
        self.store = Store(Path(self.temp.name) / provider / kind)
        self.store.save_settings({"ai_provider": provider, provider + "_model": "deepseek-chat" if provider == "deepseek" else "gpt-4.1-mini"})
        window = self.panel(mock=False)
        first_text = "首段已经到达，可以先阅读。"
        full_text = first_text + "\n完整回复补充了原因和建议。<b>纯文字</b> 📰"
        payload = {"reply": full_text}
        payload["actions"] = []
        read = lambda: self.panel_text(window)
        saved = lambda: self.store.list_assistant_messages(window.current_session_id)
        gate = self.gate()
        response = GatedSSE(provider, payload, first_text, gate)
        signals = Mock()
        window.plan_ready.connect(signals)
        started = time.monotonic()
        with patch("zhigeng.ai.urlopen", return_value=response) as opened:
            self.submit(window)
            self.wait_until(lambda: first_text in read() and response.blocked.is_set())
            first_ms = round((time.monotonic() - started) * 1000)
            self.assertFalse(gate.is_set())
            self.assertTrue(window.busy)
            self.assertNotIn("完整回复", read())
            self.assertFalse(any(row["role"] == "assistant" for row in saved()))
            signals.assert_not_called()
            original_bubble = window._stream_body
            QTest.qWait(70)
            screenshot = None
            if self.app.platformName() == "windows":
                folder = Path(__file__).resolve().parents[1] / "artifacts" / "desktop-v025"
                folder.mkdir(parents=True, exist_ok=True)
                screenshot = str(folder / (kind + "-" + provider + "-partial.png"))
                self.assertTrue(window.grab().save(screenshot))
            gate.set()
            self.wait_until(lambda: not window.busy)
        self.assertEqual(read().count(full_text), 1)
        self.assertEqual([row["content"] for row in saved() if row["role"] == "assistant"], [full_text])
        self.assertIs(window._stream_body, original_bubble)
        self.assertEqual(sum(role == "assistant" for role, _, _ in window._message_widgets), 1)
        signals.assert_called_once()
        body = json.loads(opened.call_args.args[0].data)
        self.assertIs(body["stream"], True)
        opened.assert_called_once()
        self.evidence.append({"provider": provider, "window": kind, "first_text_ms_fixture": first_ms,
                              "first_text_visible_while_terminal_blocked": True,
                              "no_assistant_persist_or_actions_before_terminal": True,
                              "same_bubble_exactly_one_final_reply": True,
                              "reply_saved_once_after_validation": True, "screenshot": screenshot})

    def test_real_sidebar_service_stream_to_window_for_both_providers(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider):
                self._service_sse_acceptance(provider)

if __name__ == "__main__":
    unittest.main()
