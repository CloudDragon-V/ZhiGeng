from copy import deepcopy
from functools import partial
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng import ai
from zhigeng.discussion import DiscussionService, validate_preference_patch
from zhigeng.store import Store
from test_inline_comments_backend_v022 import FIVE
from brief_fixture_v026 import LONG_BRIEF


def response(provider, payload, **extra):
    content = json.dumps(payload, ensure_ascii=False)
    if provider == "deepseek":
        result = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    else:
        result = {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": content}]}]}
    result["usage"] = {"total_tokens": 70}
    result.update(extra)
    return result


class DiscussionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name))
        self.service = DiscussionService(self.store)
        self.item = {"id": "article-1", "title": "测试新闻", "summary": "原始摘要",
                     "ai_summary": "整理过的摘要", "article_content": "来源文章内容", "content_scope": "source_summary"}
        self.secret_mock = patch("zhigeng.credentials.get_secret", return_value="synthetic-selected-provider-key").start()
        self.addCleanup(patch.stopall)

    def ledger(self):
        with self.store._db() as db:
            return db.execute("SELECT status,usage FROM ai_calls ORDER BY rowid").fetchall()

    def test_old_article_appraisal_uses_selected_provider_without_settings_write(self):
        before = deepcopy(self.store.get_settings())
        for provider in ("openai", "deepseek"):
            self.store.save_settings({"ai_provider": provider})
            with patch("zhigeng.ai._request_json", return_value=response(provider, {"appraisal": FIVE})) as request:
                result = self.service.appraise(self.item)
            self.assertEqual(result, FIVE)
            self.assertEqual(request.call_args.args[3], provider)
        self.assertEqual(self.store.get_settings()["profile"], before["profile"])
        self.assertEqual(len(self.ledger()), 2)

    def test_invalid_appraisal_rejected(self):
        for value in ({"appraisal": ""}, {"appraisal": "x" * 1201}, {"appraisal": [], "profile": "new"}):
            with patch("zhigeng.ai._request_json", return_value=response("openai", value)), self.assertRaises(ai.AIError):
                self.service.appraise(self.item)

    def test_title_only_appraisal_is_rejected_before_network(self):
        with patch("zhigeng.ai._request_json") as request, self.assertRaisesRegex(ai.AIError, "只有标题"):
            self.service.appraise({"title": "一个新闻标题", "content_scope": "title_only"})
        request.assert_not_called()
        self.assertEqual(self.ledger(), [])


class PreferenceValidationTests(unittest.TestCase):
    def test_validation_never_accepts_secrets_provider_model_or_schedule(self):
        for key in ("api_key", "zhihu", "ai_provider", "openai_model", "morning_time", "file"):
            with self.subTest(key=key), self.assertRaises(ai.AIError):
                validate_preference_patch({key: "bad"})


class AppraisalCurationTests(unittest.TestCase):
    def test_curated_appraisal_schema_and_legacy_compatibility(self):
        item = {"id": "1"}
        old = {"id": "1", "summary": LONG_BRIEF, "category": "时事", "attention": "知道就好", "quality": "正常"}
        validate_legacy = partial(ai.validate_result, include_comments=False)
        self.assertIn("appraisal", ai.SCHEMA["properties"]["items"]["items"]["required"])
        with self.assertRaises(ai.AIError):
            ai.validate_result({"items": [old]}, [item])
        self.assertEqual(validate_legacy({"items": [old]}, [item])[0]["appraisal"], "")
        self.assertEqual(validate_legacy({"items": [dict(old, appraisal="具体分析")]}, [item])[0]["appraisal"], "具体分析")
        # A style-filtered appraisal can be empty while its valid summary stays.
        # Engine revalidates these already-cleaned rows before persistence.
        for value in ("", "  \n", "这并不意味着所有设备都支持。"):
            result = validate_legacy({"items": [dict(old, appraisal=value)]}, [item])
            self.assertEqual(result[0]["appraisal"], "")
            self.assertEqual(result[0]["summary"], old["summary"])
            self.assertEqual(validate_legacy({"items": result}, [item]), result)
        with self.assertRaises(ai.AIError):
            validate_legacy({"items": [dict(old, appraisal=42)]}, [item])
        too_long = validate_legacy({"items": [dict(old, appraisal="x" * 1201)]}, [item])
        self.assertEqual(too_long[0]["appraisal"], "")
        self.assertEqual(too_long[0]["summary"], old["summary"])


if __name__ == "__main__":
    unittest.main()
