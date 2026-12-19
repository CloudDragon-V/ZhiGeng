"""Current-message authorization and executable topic plans for both providers."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng.ai import AIError
from zhigeng.assistant_service import (
    ACTION_SCHEMA, CHANGE_FIELDS, ReadingAssistantService, topic_digest_request, validate_actions,
)
from zhigeng.store import Store, DEFAULT_SETTINGS


def raw_action(kind="generate_topic_digest", topic="AI大模型发展", count=None, **extra):
    return {"type": kind, "target_id": None, "changes": None, "page": None, "category": None,
            "topic": topic, "max_items": count, **extra}


class AssistantTopicIntentTests(unittest.TestCase):
    def setUp(self):
        self.context = {"settings": deepcopy(DEFAULT_SETTINGS), "items": [], "sources": []}

    def test_common_requests_keep_topic_and_per_issue_count(self):
        cases = [
            ("给我来一期关于AI大模型发展的简报", "AI大模型发展", None),
            ("帮我做一份机器人简报", "机器人", None),
            ("整理一份房地产主题简报，8条", "房地产", 8),
            ("生成「新能源汽车」简报", "新能源汽车", None),
            ("帮我生成最近一周AI大模型的发展的简报", "最近一周AI大模型的发展", None),
            ("请以国内新能源汽车为主题生成简报", "国内新能源汽车", None),
            ("生成一期简报，主题是新能源汽车，8条", "新能源汽车", 8),
            ("生成八条机器人简报", "机器人", 8),
            ("请帮我整理关于AI的简报，1条", "AI", 1),
        ]
        for text, topic, count in cases:
            with self.subTest(text=text):
                result = validate_actions([raw_action(topic=topic, count=count)], text, self.context)
                expected = {"type": "generate_topic_digest", "topic": topic}
                if count is not None:
                    expected["max_items"] = count
                self.assertEqual(result, [expected])

    def test_negative_questions_quotes_and_old_content_are_not_requests(self):
        texts = ["不要生成AI大模型发展简报", "不要整理AI大模型发展简报", "不用给我AI大模型发展简报",
                 "不生成AI大模型发展简报", "如何生成AI大模型发展简报？", "可以生成AI大模型发展简报吗？",
                 "他说生成AI大模型发展简报", "分析这句话：‘给我生成AI大模型发展简报’",
                 "‘生成AI大模型发展简报’", "> 生成AI大模型发展简报", "```生成AI大模型发展简报```", "好的", "继续"]
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(topic_digest_request(text))
                with self.assertRaises(AIError):
                    validate_actions([raw_action()], text, self.context)

    def test_rejected_topic_cannot_borrow_positive_request(self):
        text = "不要生成房地产简报，生成AI大模型发展简报"
        with self.assertRaises(AIError):
            validate_actions([raw_action(topic="房地产")], text, self.context)
        self.assertEqual(validate_actions([raw_action()], text, self.context)[0]["topic"], "AI大模型发展")

    def test_model_cannot_change_or_drop_topic_constraints(self):
        for topic in ("机器人", "AI大模型发展", "最近一周国外AI大模型的发展"):
            with self.subTest(topic=topic), self.assertRaises(AIError):
                validate_actions([raw_action(topic=topic)], "整理最近一周国内AI大模型的发展的简报", self.context)
        result = validate_actions([raw_action(topic=" AI 大模型发展 ")], "生成AI大模型发展简报", self.context)
        self.assertEqual(result[0]["topic"], "AI大模型发展")

    def test_following_scope_constraints_are_kept_verbatim(self):
        cases = [("帮我做一份AI大模型简报，重点看最近一周的进展", "AI大模型，重点看最近一周的进展"),
                 ("整理一份房地产简报，只看国内", "房地产，只看国内"),
                 ("给我生成机器人简报，不要用旧资料", "机器人，不要用旧资料"),
                 ("生成AI简报，8条，只看国内，重点看最近一周", "AI，只看国内，重点看最近一周")]
        for text, topic in cases:
            with self.subTest(text=text):
                result = validate_actions([raw_action(topic=topic)], text, self.context)[0]
                self.assertEqual(result["topic"], topic)
                with self.assertRaises(AIError):
                    validate_actions([raw_action(topic=topic.split("，")[0])], text, self.context)

    def test_chat_only_request_blocks_topic_and_plain_refresh(self):
        for text in ("给我来一期AI简报，但不要保存到列表", "生成AI简报，仅在对话中回答", "生成AI简报，不用保存"):
            with self.subTest(text=text):
                self.assertIsNone(topic_digest_request(text))
                for action in (raw_action(topic="AI"), raw_action(kind="refresh", topic=None)):
                    with self.assertRaises(AIError):
                        validate_actions([action], text, self.context)

    def test_model_count_cannot_override_user_or_appear_without_request(self):
        for text, count in (("生成AI大模型发展简报", 8), ("生成AI大模型发展简报，8条", 10),
                            ("生成AI大模型发展简报，8条", True), ("生成AI大模型发展简报，21条", 21)):
            with self.subTest(text=text,count=count), self.assertRaises(AIError):
                validate_actions([raw_action(count=count)], text, self.context)
        # Explicit count is retained even if model omitted it.
        self.assertEqual(validate_actions([raw_action()], "生成AI大模型发展简报，8条", self.context)[0]["max_items"], 8)

    def test_sort_and_retrieval_follow_the_request_even_if_model_interchanges_the_actions(self):
        fetch = raw_action(kind="fetch_briefs", topic=None)
        shuffle = raw_action(kind="refresh", topic=None)
        self.assertEqual(validate_actions([fetch], "帮我刷新简报", self.context), [{"type": "refresh"}])
        self.assertEqual(validate_actions([shuffle], "获取10条简报", self.context), [{"type": "fetch_briefs"}])

    def test_plain_refresh_stays_refresh_but_topic_refresh_becomes_topic(self):
        old = {k: v for k, v in raw_action(kind="refresh", topic=None).items() if k not in ("topic", "max_items")}
        self.assertEqual(validate_actions([old], "帮我刷新简报", self.context), [{"type": "refresh"}])
        self.assertEqual(validate_actions([old], "帮我做一份机器人简报", self.context),
                         [{"type": "generate_topic_digest", "topic": "机器人"}])

    def test_other_actions_cannot_carry_topic_or_change_global_preferences(self):
        with self.assertRaises(AIError):
            validate_actions([raw_action(kind="refresh")], "刷新简报", self.context)
        changes = dict.fromkeys(CHANGE_FIELDS) | {"profile": "以后只看AI"}
        with self.assertRaises(AIError):
            validate_actions([raw_action(kind="update_preferences", topic=None, changes=changes)],
                             "生成AI大模型发展简报", self.context)
        changes = dict.fromkeys(CHANGE_FIELDS) | {"max_items": 8}
        with self.assertRaises(AIError):
            validate_actions([raw_action(kind="update_schedule", topic=None, changes=changes)],
                             "整理房地产主题简报，8条", self.context)

    def test_schema_requires_nullable_topic_fields_for_strict_models(self):
        self.assertEqual(set(ACTION_SCHEMA["properties"]), set(ACTION_SCHEMA["required"]))
        self.assertIn("generate_topic_digest", ACTION_SCHEMA["properties"]["type"]["enum"])
        self.assertFalse(ACTION_SCHEMA["additionalProperties"])


class AssistantTopicServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.service = ReadingAssistantService(self.store)

    def request(self, provider, text, actions, history=None):
        self.store.save_settings({"ai_provider": provider})
        content = json.dumps({"reply": "这里是当前文章的一段总结。", "actions": actions}, ensure_ascii=False)
        response = ({"choices": [{"finish_reason": "stop", "message": {"content": content}}]} if provider == "deepseek"
                    else {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": content}]}]})
        with patch("zhigeng.credentials.get_secret", return_value="test-only"), patch("zhigeng.ai._request_json", return_value=response) as mocked:
            return self.service.reply(text, history=history), mocked

    def test_both_providers_emit_actual_job_when_model_only_chats(self):
        for provider in ("openai", "deepseek"):
            self.store.save_settings({"ai_provider": provider})
            before = self.store.get_settings()
            result, mocked = self.request(provider, "给我来一期关于AI大模型发展的简报，8条", [])
            self.assertEqual(result["actions"], [{"type": "generate_topic_digest", "topic": "AI大模型发展", "max_items": 8}])
            self.assertIn("保存为新一期", result["reply"])
            self.assertEqual(self.store.get_settings(), before)
            body = mocked.call_args.args[1]
            supplied = json.loads(body["input"] if provider == "openai" else body["messages"][-1]["content"])
            self.assertEqual(supplied["explicit_topic_request"], result["actions"][0])

    def test_invalid_model_plan_is_not_repaired_or_executed(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), self.assertRaises(AIError):
                self.request(provider, "生成AI大模型发展简报", [raw_action(topic="房地产")])

    def test_history_topic_cannot_trigger_job_on_continue(self):
        result, _ = self.request("openai", "继续", [], history=[{"role": "user", "content": "生成AI大模型发展简报"}])
        self.assertEqual(result["actions"], [])
        with self.assertRaises(AIError):
            self.request("openai", "继续", [raw_action()], history=[{"role": "user", "content": "生成AI大模型发展简报"}])

    def test_chat_only_request_is_not_auto_completed(self):
        result, _ = self.request("openai", "给我来一期AI简报，但不要保存到列表", [])
        self.assertEqual(result["actions"], [])


if __name__ == "__main__":
    unittest.main()
