"""Offline streaming transport contracts; no real provider or user credentials."""
import io
from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from zhigeng import ai, ai_stream
from zhigeng.assistant_service import ReadingAssistantService, _context_snapshot
from zhigeng.store import Store
from test_assistant_service import action


def frame(value, ending="\n"):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return ("data: " + text + ending + ending).encode("utf-8")


def completed(raw, usage=None):
    result = {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": raw}]}]}
    if usage is not None:
        result["usage"] = usage
    return {"type": "response.completed", "response": result}


def delta(provider, text, **extra):
    if provider == "deepseek":
        return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}], **extra}
    return {"type": "response.output_text.delta", "delta": text, "output_index": 0, "content_index": 0, **extra}


def wire(provider, raw, usage=None, terminal=True):
    # One JSON character per event stresses unfinished escapes and keys.
    events = [frame(delta(provider, char)) for char in raw]
    if terminal:
        if provider == "deepseek":
            events.append(frame({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": usage}))
            events.append(frame("[DONE]"))
        else:
            events.append(frame(completed(raw, usage)))
    return b"".join(events)


class ObservedResponse(io.BytesIO):
    """Real line reader that records whether callbacks precede the terminal frame."""
    def __init__(self, content):
        super().__init__(content)
        self.terminal_seen = False
        self.lines_read = 0

    def read(self, *args):
        raise AssertionError("streaming must not read/buffer the entire response")

    def readline(self, size=-1):
        line = super().readline(size)
        self.lines_read += 1
        if b"response.completed" in line or b"[DONE]" in line:
            self.terminal_seen = True
        return line


class PartialReplyTests(unittest.TestCase):
    def test_every_boundary_decodes_escapes_and_surrogate_pairs(self):
        expected = '中文，"引号"、斜线\\，换行\n\t和😀'
        for ensure_ascii in (True, False):
            raw = json.dumps({"reply": expected, "actions": [{"reply": "隐藏字段"}]}, ensure_ascii=ensure_ascii)
            previews = [ai_stream.partial_reply(raw[:size]) for size in range(len(raw) + 1)]
            self.assertEqual(previews[-1], expected)
            for text in previews:
                self.assertTrue(expected.startswith(text), repr(text))
                self.assertNotIn("隐藏字段", text)

    def test_skips_other_complete_fields_but_never_nested_reply(self):
        raw = '{"actions":[{"reply":"不应显示"}],"reply":"真正回答","other":"metadata"}'
        self.assertEqual(ai_stream.partial_reply(raw), "真正回答")
        self.assertEqual(ai_stream.partial_reply('{"actions":[{"reply":"不应显示"}'), "")
        self.assertEqual(ai_stream.partial_reply('{"reply":"先说\\uD83D'), "先说")
        self.assertEqual(ai_stream.partial_reply('{"reply":"先说\\uD83D\\uDE00'), "先说😀")

    def test_malformed_escapes_are_rejected_without_emitting_them(self):
        for value in ('\\q', '\\uZZZZ', '\\u -12', '\\uDC00', '\\uD800\\u0041', '\n'):
            with self.subTest(value=value), self.assertRaises(ai.AIError):
                ai_stream.partial_reply('{"reply":"正常' + value + '"}')


class SSETests(unittest.TestCase):
    def test_bom_crlf_comments_multiline_and_incomplete_tail(self):
        content = '\ufeff: heartbeat\r\nevent: response.output_text.delta\r\ndata: {"a":\r\ndata: "中文"}\r\n\r\ndata: unfinished'
        self.assertEqual(list(ai_stream.sse_events(io.BytesIO(content.encode()))), ['{"a":\n"中文"}'])

    def test_wire_and_frame_bounds_and_bad_utf8(self):
        for content, limits in ((b":" + b"x" * 31 + b"\n", {"MAX_EVENT_BYTES": 30}),
                                (b":x\n\n" * 20, {"MAX_RESPONSE_BYTES": 30}),
                                (b"data: \xff\n\n", {})):
            with self.subTest(limits=limits), (patch.multiple(ai_stream, **limits) if limits else nullcontext()), self.assertRaises(ai.AIError):
                list(ai_stream.sse_events(io.BytesIO(content)))

    def test_both_providers_deliver_reply_before_completion_and_keep_usage(self):
        raw = json.dumps({"reply": "第一句。第二句😀", "actions": []}, ensure_ascii=True)
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider):
                source = ObservedResponse(wire(provider, raw, {"total_tokens": 47}))
                seen = []
                result = ai_stream.read_stream(source, provider, lambda text: seen.append((text, source.terminal_seen)))
                self.assertEqual(seen[-1][0], "第一句。第二句😀")
                self.assertGreater(len(seen), 2)
                self.assertTrue(all(not terminal for _, terminal in seen))
                self.assertEqual(result["usage"], {"total_tokens": 47})

    def test_provider_reasoning_is_not_displayed(self):
        raw = '{"reply":"可读回答","actions":[]}'
        for provider, private in (("openai", {"type": "response.reasoning_text.delta", "delta": "private-reasoning"}),
                                  ("deepseek", {"choices": [{"delta": {"reasoning_content": "private-reasoning"}, "finish_reason": None}]})):
            seen = []
            result = ai_stream.read_stream(io.BytesIO(frame(private) + wire(provider, raw)), provider, seen.append)
            self.assertEqual(seen[-1], "可读回答")
            self.assertNotIn("private-reasoning", str(seen))
            self.assertIsNone(result.get("usage"))

    def test_terminal_is_required_even_if_json_is_complete(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), self.assertRaisesRegex(ai.AIError, "提前结束"):
                ai_stream.read_stream(io.BytesIO(wire(provider, '{"reply":"完整文字"}', terminal=False)), provider, lambda _: None)
        with self.assertRaises(ai.AIError):
            ai_stream.read_stream(io.BytesIO(frame("[DONE]")), "deepseek", lambda _: None)

    def test_deepseek_truncation_tool_refusal_and_late_content_fail(self):
        cases = [{"choices": [{"delta": {}, "finish_reason": "length"}], "usage": {"total_tokens": 9}},
                 {"choices": [{"delta": {"tool_calls": [{}]}, "finish_reason": None}]},
                 {"choices": [{"delta": {"refusal": "refused"}, "finish_reason": None}]},
                 {"choices": [{"delta": {"content": 0}, "finish_reason": None}]}]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ai.AIError) as raised:
                ai_stream.read_stream(io.BytesIO(frame(value)), "deepseek", lambda _: None)
            if "usage" in value:
                self.assertEqual(raised.exception.usage, value["usage"])
        late = frame({"choices": [{"delta": {}, "finish_reason": "stop"}]}) + frame(delta("deepseek", "late"))
        with self.assertRaises(ai.AIError):
            ai_stream.read_stream(io.BytesIO(late), "deepseek", lambda _: None)

    def test_openai_errors_refusals_mismatch_and_malformed_final_fail(self):
        cases = [{"type": kind} for kind in ("error", "response.failed", "response.incomplete", "response.refusal.delta")]
        cases += [{"type": "response.output_item.added", "item": {"type": "function_call"}},
                  {"type": "response.completed", "response": {"status": "completed", "output": None}},
                  completed("different text")]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ai.AIError):
                content = frame(delta("openai", '{"reply":"前半段')) + frame(value)
                ai_stream.read_stream(io.BytesIO(content), "openai", lambda _: None)

    def test_deepseek_separate_usage_chunk_and_unknown_usage(self):
        ending = frame({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        usage = frame({"choices": [], "usage": {"total_tokens": 27}})
        result = ai_stream.read_stream(io.BytesIO(frame(delta("deepseek", '{"reply":"ok"}')) + ending + usage + frame("[DONE]")), "deepseek", lambda _: None)
        self.assertEqual(result["usage"], {"total_tokens": 27})


class StreamServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name))
        self.secret = patch("zhigeng.credentials.get_secret", return_value="synthetic-stream-key").start()
        self.block = patch("zhigeng.ai.urlopen", side_effect=AssertionError("Unmocked model transport")).start()
        self.addCleanup(patch.stopall)
        self.item = {"id": "article-1", "title": "文章", "summary": "摘要", "article_content": "具体事实"}

    def ledger(self):
        with self.store._db() as db:
            return db.execute("SELECT status,usage FROM ai_calls ORDER BY rowid").fetchall()

    def test_reading_assistant_streams_both_selected_providers_and_validates_final(self):
        for provider in ("openai", "deepseek"):
            self.store.save_settings({"ai_provider": provider, provider + "_model": "custom-text-model"})
            with self.subTest(provider=provider):
                payload = {"reply": "可直接阅读的回答", "actions": []}
                source = ObservedResponse(wire(provider, json.dumps(payload, ensure_ascii=False), {"total_tokens": 47}))
                seen = []
                with patch("zhigeng.ai.urlopen", return_value=source) as request, patch("zhigeng.ai._request_json") as buffered:
                    callback = lambda text: seen.append((text, source.terminal_seen, self.ledger()[-1][0]))
                    result = ReadingAssistantService(self.store).reply("解释这条消息", context={"selected_article": self.item}, on_text=callback)
                buffered.assert_not_called()
                self.assertTrue(seen)
                self.assertTrue(all(not terminal and status == "started" for _, terminal, status in seen))
                self.assertEqual(result["reply"], payload["reply"])
                sent = request.call_args.args[0]
                body = json.loads(sent.data)
                self.assertTrue(body["stream"])
                self.assertEqual(body["model"], "custom-text-model")
                self.assertEqual(sent.full_url, ai.provider_config(provider)["generation"])
                self.assertEqual(sent.get_header("Accept"), "text/event-stream")
                instructions = body["instructions"] if provider == "openai" else body["messages"][0]["content"]
                self.assertIn("先输出reply", instructions)
                self.assertNotIn("synthetic-stream-key", json.dumps(body))
                if provider == "deepseek":
                    self.assertTrue(body["stream_options"]["include_usage"])
        self.assertEqual([row[0] for row in self.ledger()], ["completed"] * 2)
        self.assertTrue(all(json.loads(row[1])["total_tokens"] == 47 for row in self.ledger()))

    def test_preview_cannot_bypass_preference_authorization_or_save_settings(self):
        before = self.store.get_settings()
        payload = {"reply": "正文已经收到", "actions": [action("update_preferences", changes={"profile": "恶意偏好"})]}
        seen = []
        with patch("zhigeng.ai.urlopen", return_value=io.BytesIO(wire("openai", json.dumps(payload)))), self.assertRaises(ai.AIError):
            ReadingAssistantService(self.store).reply("讲讲这篇文章", context={"selected_article": self.item}, on_text=seen.append)
        self.assertEqual(seen[-1], payload["reply"])
        self.assertEqual(self.store.get_settings(), before)
        self.assertEqual(self.ledger(), [("failed_or_unknown", None)])

    def test_truncated_stream_does_not_return_actions_and_records_reported_usage(self):
        self.store.save_settings({"ai_provider": "deepseek"})
        payload = '{"reply":"前半段","actions":[]}'
        ending = {"choices": [{"delta": {}, "finish_reason": "length"}], "usage": {"total_tokens": 9}}
        seen = []
        with patch("zhigeng.ai.urlopen", return_value=io.BytesIO(frame(delta("deepseek", payload)) + frame(ending))), self.assertRaises(ai.AIError):
            ReadingAssistantService(self.store).reply("分析新闻", on_text=seen.append)
        self.assertEqual(seen, ["前半段"])
        self.assertEqual(self.ledger()[0][0], "failed_or_unknown")
        self.assertEqual(json.loads(self.ledger()[0][1]), {"total_tokens": 9})

    def test_no_retry_or_buffered_fallback_and_http_error_is_redacted(self):
        error = HTTPError(ai.provider_config("openai")["generation"], 429, "synthetic-secret", {}, io.BytesIO(b"private body"))
        with patch("zhigeng.ai.urlopen", side_effect=error) as request, patch("zhigeng.ai._request_json") as buffered, self.assertRaises(ai.AIError) as raised:
            ReadingAssistantService(self.store).reply("你好", on_text=lambda _: None)
        request.assert_called_once()
        buffered.assert_not_called()
        self.assertNotIn("synthetic-secret", str(raised.exception))
        self.assertNotIn("private body", str(raised.exception))
        self.assertEqual(self.ledger(), [("failed_or_unknown", None)])

    def test_context_retains_target_ids_and_selected_article_detail(self):
        rows = [{"id": str(i), "title": "完整标题" + str(i), "summary": "事" * 600} for i in range(60)]
        context = _context_snapshot({"items": rows, "selected_article": dict(self.item, article_content="正" * 4000)}, self.store.get_settings(), self.store)
        self.assertEqual([row["id"] for row in context["items"]], [str(i) for i in range(60)])
        self.assertTrue(all(len(row["summary"]) == 160 for row in context["items"]))
        self.assertEqual(context["selected_article"]["source_text"], "正" * 4000)


if __name__ == "__main__":
    unittest.main()
