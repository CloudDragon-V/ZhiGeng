"""Bounded SSE transport and reply-only previews for structured chat outputs.

Previews are display data. The caller must validate the completed JSON before
saving a message or applying any proposed action or preference change.
"""
from __future__ import annotations

import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request

from . import ai

MAX_RESPONSE_BYTES = 2_000_000
MAX_EVENT_BYTES = 500_000
MAX_CONTENT = 24_000


def partial_reply(raw):
    """Decode only a top-level reply string, tolerating unfinished JSON escapes."""
    decoder = json.JSONDecoder()
    index = len(raw) - len(raw.lstrip())
    if index >= len(raw) or raw[index] != "{":
        return ""
    index += 1
    while index < len(raw):
        index += len(raw[index:]) - len(raw[index:].lstrip())
        try:
            key, index = decoder.raw_decode(raw, index)
        except json.JSONDecodeError:
            return ""
        if not isinstance(key, str):
            return ""
        index += len(raw[index:]) - len(raw[index:].lstrip())
        if index >= len(raw) or raw[index] != ":":
            return ""
        index += 1
        index += len(raw[index:]) - len(raw[index:].lstrip())
        if key == "reply":
            return _partial_string(raw, index)
        try:
            _, index = decoder.raw_decode(raw, index)
        except json.JSONDecodeError:
            return ""
        index += len(raw[index:]) - len(raw[index:].lstrip())
        if index >= len(raw) or raw[index] != ",":
            return ""
        index += 1
    return ""


def _partial_string(raw, index):
    if index >= len(raw) or raw[index] != '"':
        return ""
    index += 1
    output = []
    escapes = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
    while index < len(raw):
        char = raw[index]
        index += 1
        if char == '"':
            break
        if char == "\\":
            if index >= len(raw):
                break
            escape = raw[index]
            index += 1
            if escape in escapes:
                output.append(escapes[escape])
                continue
            if escape != "u":
                raise ai.AIError("AI 流式回复包含无效转义")
            if index + 4 > len(raw):
                break
            if not re.fullmatch(r"[0-9a-fA-F]{4}", raw[index:index + 4]):
                raise ai.AIError("AI 流式回复包含无效字符")
            point = int(raw[index:index + 4], 16)
            index += 4
            if 0xD800 <= point <= 0xDBFF:
                if index + 6 > len(raw):
                    break
                if raw[index:index + 2] != "\\u":
                    raise ai.AIError("AI 流式回复包含无效字符")
                if not re.fullmatch(r"[0-9a-fA-F]{4}", raw[index + 2:index + 6]):
                    raise ai.AIError("AI 流式回复包含无效字符")
                low = int(raw[index + 2:index + 6], 16)
                if not 0xDC00 <= low <= 0xDFFF:
                    raise ai.AIError("AI 流式回复包含无效字符")
                point = 0x10000 + ((point - 0xD800) << 10) + low - 0xDC00
                index += 6
            elif 0xDC00 <= point <= 0xDFFF:
                raise ai.AIError("AI 流式回复包含无效字符")
            output.append(chr(point))
        else:
            if ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF:
                raise ai.AIError("AI 流式回复包含无效字符")
            output.append(char)
    return "".join(output)


def sse_events(response):
    """Read one wire line at a time, never buffering the entire HTTP response."""
    total = event_bytes = 0
    data = []
    first = True
    started = time.monotonic()
    while True:
        if time.monotonic() - started > 180:
            raise ai.AIError("AI 流式回复用时过长，本次已停止接收")
        line = response.readline(MAX_EVENT_BYTES + 1)
        if not line:
            break
        total += len(line)
        event_bytes += len(line)
        if total > MAX_RESPONSE_BYTES or event_bytes > MAX_EVENT_BYTES:
            raise ai.AIError("AI 流式响应超过读取上限")
        try:
            line = line.decode("utf-8").rstrip("\r\n")
        except (UnicodeError, AttributeError):
            raise ai.AIError("AI 流式响应编码无效") from None
        if first:
            line = line.lstrip("\ufeff")
            first = False
        if not line:
            if data:
                yield "\n".join(data)
            data = []
            event_bytes = 0
        elif line.startswith("data:"):
            value = line[5:]
            data.append(value[1:] if value.startswith(" ") else value)
    # An unterminated SSE frame is not a completed response.


def read_stream(response, provider, on_text):
    state = {"usage": None}
    try:
        return _read_stream(response, provider, on_text, state)
    except Exception as exc:
        # A late protocol/network failure may still carry provider-reported usage.
        exc.usage = state["usage"]
        raise


def _read_stream(response, provider, on_text, state):
    raw = ""
    preview = ""
    finish = None
    usage = None
    target = None
    for event in sse_events(response):
        if event == "[DONE]":
            if provider != "deepseek" or finish != "stop":
                raise ai.AIError("AI 流式回复未完整生成，未采用部分结果")
            return {"choices": [{"finish_reason": "stop", "message": {"content": raw}}], "usage": usage}
        try:
            value = json.loads(event)
        except (TypeError, ValueError):
            raise ai.AIError("AI 流式响应格式无效") from None
        if not isinstance(value, dict) or value.get("error"):
            raise ai.AIError("AI 流式回复中断，请稍后重试")
        delta = ""
        if provider == "deepseek":
            if value.get("usage") is not None:
                usage = value["usage"]
                state["usage"] = usage
            choices = value.get("choices")
            if not isinstance(choices, list) or len(choices) > 1:
                raise ai.AIError("AI 流式候选结果无效")
            if choices:
                choice = choices[0]
                if not isinstance(choice, dict) or choice.get("index", 0) != 0:
                    raise ai.AIError("AI 流式候选结果无效")
                part = choice.get("delta", {})
                if not isinstance(part, dict) or part.get("tool_calls") or part.get("refusal"):
                    raise ai.AIError("AI 未返回有效文字回复")
                delta = part.get("content")
                if delta is None:
                    delta = ""
                if finish is not None and delta:
                    raise ai.AIError("AI 流式回复完成状态异常")
                if choice.get("finish_reason") is not None:
                    finish = choice["finish_reason"]
                    if finish != "stop":
                        raise ai.AIError("AI 回复被截断或未完整生成，未采用部分结果")
        else:
            kind = value.get("type", "")
            if not isinstance(kind, str):
                raise ai.AIError("AI 流式响应事件无效")
            response_value = value.get("response")
            if isinstance(response_value, dict) and response_value.get("usage") is not None:
                state["usage"] = response_value["usage"]
            if kind in ("error", "response.failed", "response.incomplete") or kind.startswith("response.refusal."):
                raise ai.AIError("AI 回复未完整生成，未采用部分结果")
            if kind == "response.output_item.added":
                item = value.get("item", {})
                if not isinstance(item, dict) or item.get("type") not in ("message", "reasoning"):
                    raise ai.AIError("AI 返回了未授权的工具操作")
            if kind == "response.output_text.delta":
                location = (value.get("output_index", 0), value.get("content_index", 0))
                if target is not None and location != target:
                    raise ai.AIError("AI 返回了多个结构化回复，未采用")
                target = location
                delta = value.get("delta")
            elif kind == "response.completed":
                result = value.get("response")
                if not isinstance(result, dict) or result.get("status") != "completed":
                    raise ai.AIError("AI 流式回复完成状态异常")
                chunks = []
                output = result.get("output")
                if not isinstance(output, list):
                    raise ai.AIError("AI 流式回复完成结果无效")
                for item in output:
                    if not isinstance(item, dict) or item.get("type") not in (None, "message", "reasoning"):
                        raise ai.AIError("AI 返回了未授权的工具操作")
                    parts = item.get("content", [])
                    if not isinstance(parts, list):
                        raise ai.AIError("AI 流式回复完成结果无效")
                    for part in parts:
                        if not isinstance(part, dict) or part.get("type") == "refusal":
                            raise ai.AIError("AI 未返回有效文字回复")
                        if part.get("type") == "output_text":
                            text = part.get("text")
                            if not isinstance(text, str):
                                raise ai.AIError("AI 流式回复完成结果无效")
                            chunks.append(text)
                if sum(map(len, chunks)) > MAX_CONTENT:
                    raise ai.AIError("AI 回复超过长度限制")
                if raw and "".join(chunks) != raw:
                    raise ai.AIError("AI 流式回复与完成结果不一致，未采用")
                return result
        if not isinstance(delta, str):
            raise ai.AIError("AI 流式回复字段无效")
        if delta:
            raw += delta
            if len(raw) > MAX_CONTENT:
                raise ai.AIError("AI 回复超过长度限制")
            text = partial_reply(raw)
            if text and text != preview:
                preview = text
                on_text(text)
    raise ai.AIError("AI 连接提前结束，回复未完成；已收到的文字仅供查看")


def request_stream(endpoint, body, api_key, provider, on_text):
    config = ai.provider_config(provider)
    if endpoint != config["generation"]:
        raise ai.AIError("API 地址与服务商不匹配")
    body = dict(body, stream=True)
    if provider == "deepseek":
        body["stream_options"] = {"include_usage": True}
    request = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                      headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json",
                               "Accept": "text/event-stream", "User-Agent": "ZhiGeng/0.17"}, method="POST")
    try:
        # Use the same non-redirecting opener and test isolation as all AI calls.
        with ai.urlopen(request, timeout=75) as response:
            return read_stream(response, provider, on_text)
    except HTTPError as exc:
        reasons = {401: "密钥无效", 403: "账号无权访问", 404: "模型不存在或无权限", 429: "额度不足或请求受限"}
        code = exc.code
        exc.close()
        raise ai.AIError(f"{config['label']} HTTP {code}：{reasons.get(code, '服务请求失败')}；未自动重试") from None
    except (URLError, TimeoutError, OSError) as exc:
        error = ai.AIError(f"{config['label']} 连接中断或超时，未自动重试")
        error.usage = getattr(exc, "usage", None)
        raise error from None
