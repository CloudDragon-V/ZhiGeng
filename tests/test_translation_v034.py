"""Offline OpenAI/DeepSeek fixtures exercise actual publication and reader caching."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from brief_fixture_v026 import LONG_BRIEF
from test_appraisal_style_v014 import APPRAISAL
from zhigeng import ai
from zhigeng.engine import Engine
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.reading_policy import (brief_length, cached_translation, reading_excerpt,
                                    translation_source, source_length, translation_chunks, english_original)
from zhigeng.sources import build_item
from zhigeng.store import Store


EN = "She kept the brass key in her pocket. The train would not return until the next morning."
ZH = "她把黄铜钥匙放进口袋。那趟列车要到第二天早晨才回来。"
IMPACT = dict(event=0, event_reason="故事中的火车停运不影响读者的实际出行。",
              reading=2, reading_reason="车站场景提供了练习英文叙事时态的材料。")
SOURCE = dict(id=2, name="Fiction", category="兴趣探索", kind="rss", url="https://example.org/feed")


def sample(n):
    text = "\n".join(f"Day {i}. {EN}" for i in range(n))
    return build_item(SOURCE, "An old station", f"https://example.org/rail/{n}", text)


def response(data, provider):
    content = json.dumps(data, ensure_ascii=False)
    if provider == "deepseek":
        return {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    return {"status": "completed", "output": [{"content": [{"type": "output_text", "text": content}]}]}


class Bilingual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value="synthetic-token"))
        self.request = self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("unexpected call")))

    def test_both_services_generate_translation_in_original_call_and_keep_entire_source(self):
        for provider in ("openai", "deepseek"):
            for n in (1, 16, 84):
                with self.subTest(provider=provider, n=n):
                    store = Store(self.root / provider / str(n))
                    store.save_settings(dict(ai_enabled=True, ai_provider=provider))
                    row = sample(n)
                    store.put_items([row])
                    source = english_original(row)
                    chunks = list(translation_chunks(source))
                    short = source_length(row) <= 1000
                    translated = ["\n".join(f"第{i}段第{j}天。{ZH}" for j in range(text.count("Day")))
                                  for i, text in enumerate(chunks)]
                    translation = "\n".join(translated)
                    summary = "" if short else LONG_BRIEF[:280]
                    answer = dict(id=row["id"], translation=translated[0], appraisal=APPRAISAL,
                                  title_translation="旧车站", impact=IMPACT)
                    if not short:
                        answer["summary"] = summary
                    self.request.reset_mock()
                    self.request.side_effect = [response({"items":[answer]}, provider)] + [
                        response({"translation":part}, provider) for part in translated[1:]]
                    engine = Engine(store)
                    ready, _ = engine._apply_ai([row], store.get_settings(), lambda _: None)
                    self.assertEqual(self.request.call_count, len(chunks))
                    self.assertEqual(len(ready), 1)
                    body = self.request.call_args_list[0].args[1]
                    supplied = json.loads(body["input"] if provider == "openai" else body["messages"][-1]["content"])
                    article, = supplied["articles"]
                    self.assertEqual(article["translation_source"], chunks[0])
                    self.assertEqual(article["summary_mode"], "original" if short else "ai")
                    self.assertFalse(article["summary"].startswith(chunks[0]))
                    for call, part in zip(self.request.call_args_list[1:], chunks[1:], strict=True):
                        tail = call.args[1]
                        self.assertEqual(tail["input"] if provider == "openai" else tail["messages"][-1]["content"], part)
                    stored = Store(store.data_dir).get_item(row["id"])
                    self.assertEqual(cached_translation(stored, source), translation)
                    self.assertEqual(stored["ai_summary"], source if short else summary)
                    self.assertEqual(stored["ai_comments_status"], "ready")
                    self.assertEqual(stored["ai_impact"], IMPACT)
                    self.assertEqual(stored["ai_title_translation"], "旧车站")
                    self.assertTrue(engine.translate_article(row["id"])["cached"])
                    self.assertEqual(self.request.call_count, len(chunks))
                    reader = ArticleReaderDialog(stored, lambda _: None)
                    text = reader.browser.toPlainText()
                    self.assertIn(source + "\n原文翻译\n" + translation, text)
                    self.assertEqual(reader.title_translation_text.toPlainText(), "旧车站")
                    self.assertEqual("中文摘要" in text, not short)
                    if n == 84:
                        self.assertGreater(len(chunks), 1)
                        self.assertFalse(reader.source_action.isVisible())
                        self.assertIn(row["source_content"], reader.browser.toPlainText())
                    reader.deleteLater()

    def test_legacy_translation_is_explicit_keeps_comments_and_expires_on_edit(self):
        store = Store(self.root)
        row = dict(sample(1), ai_appraisal=APPRAISAL, ai_summary=LONG_BRIEF, read=True, saved=True)
        store.put_items([row])
        engine = Engine(store)
        reader = ArticleReaderDialog(row, lambda _: None)
        self.addCleanup(reader.deleteLater)
        self.assertNotIn(LONG_BRIEF[:20], reader.browser.toPlainText())
        self.assertIn("原文翻译", reader.browser.toPlainText())
        self.request.assert_not_called()
        self.request.side_effect = None
        self.request.return_value = response({"translation":ZH}, "openai")
        requests = []
        reader.translation_requested.connect(lambda _: requests.append(engine.translate_article(row["id"])))
        reader.browser.anchorClicked.emit(QUrl("reader:translate"))
        saved = requests[0]["item"]
        reader.show_content(saved)
        self.assertIn(ZH, reader.browser.toPlainText())
        for key in ("ai_appraisal", "ai_summary", "read", "saved"):
            self.assertEqual(saved[key], row[key])
        self.assertTrue(engine.translate_article(row["id"])["cached"])
        self.request.assert_called_once()
        store.update_article_content(row["id"], dict(article_content=EN + " The ticket was missing."))
        self.assertNotIn("ai_translation", store.get_item(row["id"]))
        with self.assertRaises(ValueError):
            store.save_translation(row["id"], translation_source(saved), ZH, saved)

    def test_no_paid_fallback_or_leak_on_disabled_ai(self):
        store = Store(self.root)
        row = sample(1)
        store.put_items([row])
        store.save_settings(dict(ai_enabled=False))
        for text in ("", "train"):
            self.assertTrue(Engine(store).translate_article(row["id"], text)["needs_settings"])
        with self.assertRaises(ValueError):
            Engine(store).translate_article(row["id"], "a" * 4001)
        self.request.assert_not_called()

    def test_translation_must_be_distinct_and_chinese(self):
        row = sample(45)
        result = dict(id=row["id"], summary=LONG_BRIEF[:330], appraisal=APPRAISAL, impact=IMPACT)
        for bad in (None, "English only", "", "汉", result["summary"]):
            with self.subTest(value=str(bad)[:8]), self.assertRaises(ai.AIError):
                ai.validate_result({"items":[dict(result, translation=bad)]}, [row])

    def test_local_excerpt_is_sentence_aligned_and_never_truncates_short_source(self):
        for count in (999,1000,1001):
            text = ("观测日志的记录。 " * 160)
            text = "".join(text.split())[:count]
            text = " ".join(text)
            self.assertEqual(brief_length(text), count)
            self.assertEqual(reading_excerpt(text)==text, count<=1000)
        long_text = "\n".join(f"Chapter {i}. {EN}" for i in range(70))
        excerpt = reading_excerpt(long_text, english=True)
        self.assertTrue(long_text.startswith(excerpt))
        self.assertTrue(excerpt.endswith("."))
        self.assertTrue(1350 <= brief_length(excerpt) <= 2000)


if __name__ == "__main__":
    unittest.main()
