"""Previously stored long answers remain available for offline AI reading."""
import unittest

from zhigeng.ai import prepare_articles
from zhigeng.assistant_service import _context_snapshot
from zhigeng.discussion import _article_context
from zhigeng.store import DEFAULT_SETTINGS
MAX_AUTHOR_TEXT = 32000


SOURCE = {"id": 13, "kind": "zhihu_author", "name": "示例作者", "category": "兴趣探索",
          "url": "https://example.org/people/example-writer", "author_id": "example-writer"}
ANSWER = "https://example.org/question/100/answer/200"


def make_answer(text):
    clipped = len(text) > MAX_AUTHOR_TEXT
    return {"id": "legacy-answer", "url": ANSWER, "title": "如何理解复杂系统的长期变化？",
            "source_content": text[:MAX_AUTHOR_TEXT], "article_content": text[:MAX_AUTHOR_TEXT],
            "platform": "zhihu", "author_id": SOURCE["author_id"], "author_profile_url": SOURCE["url"],
            "source_content_trimmed": clipped, "content_scope": "source_excerpt" if clipped else "source_full_text"}



class AuthorPayloadTests(unittest.TestCase):
    def test_complete_long_author_answer_reaches_summary_and_discussion(self):
        text = "作者逐项介绍事实、证据和推论的区别。" * 1200 + "最后一句是完整来源的结论。"
        self.assertGreater(len(text), 20000)
        self.assertLess(len(text), MAX_AUTHOR_TEXT)
        item = make_answer(text)
        summary, discussion = prepare_articles([item])[0], _article_context(item)
        self.assertEqual(summary["summary"], text)
        self.assertEqual(discussion["source_text"], text)
        self.assertFalse(summary["source_text_truncated"])
        self.assertFalse(discussion["source_text_truncated"])

    def test_browser_truncation_propagates_without_claiming_full_text(self):
        item = make_answer("正文中的实际证据。" * 5000)
        self.assertTrue(item["source_content_trimmed"])
        self.assertEqual(len(item["article_content"]), MAX_AUTHOR_TEXT)
        for payload in (prepare_articles([item])[0], _article_context(item)):
            self.assertTrue(payload["source_text_truncated"])
            self.assertEqual(payload["content_scope"], "source_excerpt")

    def test_assistant_selected_article_preserves_long_material_and_author_identity(self):
        item = make_answer("这是一段供讨论的作者原文。" * 1800)
        context = _context_snapshot({"selected_article": item, "sources": []}, DEFAULT_SETTINGS, None)
        selected = context["selected_article"]
        self.assertEqual(selected["source_text"], item["source_content"])
        self.assertNotIn("author_profile_url", selected)

    def test_ordinary_articles_keep_bounded_payload_limits(self):
        item = {"id": "ordinary", "title": "普通新闻", "category": "时事", "article_content": "实际新闻正文。" * 2000}
        summary, discussion = prepare_articles([item])[0], _article_context(item)
        self.assertEqual(len(summary["summary"]), 12000)
        self.assertEqual(len(discussion["source_text"]), 8000)
        self.assertTrue(summary["source_text_truncated"])
        self.assertTrue(discussion["source_text_truncated"])


if __name__ == "__main__":
    unittest.main()
