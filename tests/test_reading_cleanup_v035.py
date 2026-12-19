"""Offline checks for vocabulary markup, stale reading data and model input."""
from copy import deepcopy
import html
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from zhigeng import ai
from zhigeng.article_content import extract_article_html, needs_article_content
from zhigeng.brief_presentation import display_summary
from zhigeng.content_quality import source_input
from zhigeng.discussion import _article_context
from zhigeng.material_cleaning import clean_material
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.reading_policy import (cached_translation, reading_excerpt, source_text,
                                    translation_fields, translation_source)
from zhigeng.sources import parse_rss
from zhigeng.store import READING_SOURCES, Store
from test_translation_v034 import response


# Reduced from the structure of the 2026-12-12 Merriam-Webster RSS entry.
FEED = dict(id=35, kind="rss", category="个人发展", name="Merriam-Webster · 每日一词",
            url="https://www.merriam-webster.com/wotd/feed/rss2", reading="english")
URL = "https://www.merriam-webster.com/word-of-the-day/labile-2026-12-12"
HEADER = "Merriam-Webster's Word of the Day for December 12, 2026 is:"
MEANING = "A labile state is one that can change very quickly."
EXAMPLE = "In spring, the labile conditions near the ridge can change with the wind."
QUOTE = '"... a labile mixture that turns green in direct sunlight ..."'
CREDIT = "— Alex Example, Sample Quarterly, 18 Sept. 2025"
HISTORY = "The word came into English through French and shares its Latin root with collapse."
PLAIN = "\n".join((HEADER, r"labile • \LAY-byle\ • adjective", MEANING, "// " + EXAMPLE,
                   "See the entry >", "Examples:", QUOTE + " " + CREDIT, "Did you know?", HISTORY))
MARKUP = rf"""<font size="-1" face="arial, helvetica">
<p><strong><font color="#000066">{HEADER}</font></strong></p>
<p><strong>labile</strong> &#149; \LAY-byle\&nbsp; &#149; <em>adjective</em><br />
<p>{MEANING}</p>
<p>// {EXAMPLE.replace('labile', '<em>labile</em>')}</p>
<p><a href="https://www.merriam-webster.com/dictionary/labile">See the entry &gt;</a></p></p>
<p><strong>Examples:</strong><br /><p>{QUOTE} — Alex Example, <em>Sample Quarterly</em>, 18 Sept. 2025</p></p>
<p><strong>Did you know?</strong><br />
<p>{HISTORY.replace("collapse", '<a href="/dictionary/collapse"><em>collapse</em></a>')}</p></p></font>"""
ZH_EXAMPLE = "春天，山脊附近的天气很不稳定，常常随风而变。"
ZH_HISTORY = "这个词经法语进入英语，与 collapse 有共同的拉丁语词根。"
ZH = "形容词，指一种容易迅速改变的状态。\n" + ZH_EXAMPLE + "\n" + ZH_HISTORY
OLD_ZH = "\n".join(("形容词，指一种容易迅速改变的状态。", "示例：", "// " + ZH_EXAMPLE,
                    "查看词条 >", "你知道吗？", ZH_HISTORY))


def article(text=PLAIN):
    return dict(id="labile", title="labile", source_name=FEED["name"], url=URL, reading="english",
                category=FEED["category"], summary=text, source_content=text, content_scope="source_full_text")


class ReadingCleanup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.request = self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("no live AI")))
        self.enterContext(patch("zhigeng.sources.urlopen", side_effect=AssertionError("no live RSS")))

    def assert_definition(self, text):
        for detail in ("LAY-byle", "adjective", MEANING, EXAMPLE, QUOTE, CREDIT, HISTORY):
            self.assertEqual(text.count(detail), 1, (detail, text))
        for noise in ("<font", "</font", "Word of the Day for", "//", "See the entry", "Examples:",
                      "Did you know?", "https://www.merriam-webster.com/dictionary/", "&nbsp;", "&#149;"):
            self.assertNotIn(noise, text)
        self.assertLess(text.index(MEANING), text.index(EXAMPLE))
        self.assertLess(text.index(EXAMPLE), text.index(QUOTE))
        self.assertLess(text.index(CREDIT), text.index(HISTORY))
        self.assertEqual(clean_material(text, article()), text)

    def test_labile_word_of_the_day_html_and_legacy_plain_text(self):
        body, scope = extract_article_html("<main><article>" + MARKUP + "</article></main>")
        self.assertEqual(scope, "source_full_text")
        for variant in (body, PLAIN, MARKUP, html.escape(MARKUP)):
            with self.subTest(prefix=variant[:40]):
                self.assert_definition(clean_material(variant, article()))

    def test_merriam_rss_description_and_content_encoded(self):
        for fields in (f"<description><![CDATA[{MARKUP}]]></description>",
                       f"<description>{html.escape(MARKUP)}</description>",
                       f"<description>{MEANING}</description><content:encoded><![CDATA[{MARKUP}]]></content:encoded>"):
            with self.subTest(prefix=fields[:48]):
                xml = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
                       f"<title>labile</title><link>{URL}</link>{fields}</item></channel></rss>")
                row, = parse_rss(xml.encode(), FEED)
                self.assertEqual(row["url"], URL)
                self.assertEqual(row["reading"], "english")
                self.assert_definition(row.get("source_content") or row["summary"])
                self.assert_definition(display_summary(row))
                self.assertEqual(translation_source(row), source_text(row))

    def test_pre_cleanup_translation_hash_is_reused_only_for_the_same_text(self):
        item = dict(article(), **translation_fields(PLAIN, OLD_ZH), saved=True, read=True, author="Merriam-Webster")
        old = deepcopy(item)
        cleaned = translation_source(item)
        self.assertNotEqual(cleaned, PLAIN)
        self.assert_definition(cleaned)
        self.assertEqual(display_summary(item), cleaned)
        self.assertEqual(cached_translation(item, cleaned), ZH)
        reader = ArticleReaderDialog(item, lambda _: None)
        self.addCleanup(reader.deleteLater)
        self.assertEqual(reader.meta_label.text().count("Merriam-Webster"), 1)
        for _ in range(2):
            self.assertEqual(reader.browser.toPlainText(), cleaned + "\n原文翻译\n" + ZH)
            reader.show_content(item)
        self.assertEqual(item, old)
        edited = dict(item, source_content=PLAIN.replace("very quickly", "within minutes"))
        self.assertEqual(cached_translation(edited, translation_source(edited)), "")
        reader.show_content(edited)
        self.assertNotIn(ZH_EXAMPLE, reader.browser.toPlainText())
        self.request.assert_not_called()

    def test_legacy_translation_matching_clean_hash_also_discards_navigation(self):
        row = article()
        source = translation_source(row)
        row.update(translation_fields(source, OLD_ZH))
        self.assertEqual(cached_translation(row, source), ZH)
        self.assertEqual(row["ai_translation"], OLD_ZH)

    def test_same_url_refetch_preserves_cache_only_until_the_article_changes(self):
        flags = dict(saved=True, read=True, feedback="useful")
        cache = dict(ai_appraisal="这条例句里的风向说明心情变化得有多快。", ai_comments_status="ready",
                     summary_edit_status="ready", summary_edit_version=2,
                     commentary={"entries": [{"author": "Observer", "summary": "A note."}]})
        for encoded in (False, True):
            with self.subTest(encoded=encoded), TemporaryDirectory() as folder:
                fields = (f"<description>{MEANING}</description><content:encoded><![CDATA[{MARKUP}]]></content:encoded>"
                          if encoded else f"<description><![CDATA[{MARKUP}]]></description>")
                xml = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
                       f"<title>labile</title><link>{URL}</link>{fields}</item></channel></rss>")
                fresh, = parse_rss(xml.encode(), FEED)
                old = dict(fresh, ai_summary=PLAIN, **flags, **cache, **translation_fields(PLAIN, OLD_ZH))
                old["source_content" if encoded else "summary"] = PLAIN
                self.assertNotEqual(PLAIN, translation_source(fresh))
                self.assertEqual(translation_source(old), translation_source(fresh))
                store = Store(Path(folder))
                store.put_items([old])
                self.assertEqual(store.put_items([fresh]), 0)
                saved = Store(Path(folder)).get_item(fresh["id"])
                for key, value in (flags | cache).items():
                    self.assertEqual(saved.get(key), value, key)
                self.assertTrue(saved.get("ai_summary"))
                self.assertEqual(cached_translation(saved, translation_source(saved)), ZH)
                # Edit a real sentence while retaining the same URL and short feed description.
                revised, = parse_rss(xml.replace("change with the wind", "shift in a moment").encode(), FEED)
                self.assertEqual(store.put_items([revised]), 0)
                edited = store.get_item(fresh["id"])
                self.assertIn("shift in a moment", source_text(edited))
                for key in (*cache, "ai_summary", "ai_translation", "translation_hash"):
                    self.assertNotIn(key, edited)
                for key, value in flags.items():
                    self.assertEqual(edited.get(key), value, key)

    def test_old_hash_cannot_translate_a_longer_excerpt_after_cleanup(self):
        raw = PLAIN + "\n" + "\n".join(
            f"Observation {i}. On the following day, the wind changed direction again.\nRead more →"
            for i in range(60))
        former = reading_excerpt(raw, english=True)
        item = dict(article(raw), **translation_fields(former, OLD_ZH))
        current = translation_source(item)
        self.assertNotEqual(clean_material(former, item), current)
        self.assertEqual(cached_translation(item, current), "")
        self.request.assert_not_called()

    def test_model_and_reader_see_the_same_clean_text_without_reintroducing_legacy_fields(self):
        item = dict(article(), ai_summary=PLAIN)
        before = deepcopy(item)
        expected = display_summary(item)
        self.assert_definition(expected)
        self.assertEqual(source_input(item)["source_content"], expected)
        prepared, = ai.prepare_articles([item])
        self.assertEqual(prepared["summary"], expected)
        context = _article_context(item)
        for key in ("summary", "brief_summary", "source_text"):
            self.assertEqual(context[key], expected)
        reply = dict(id=item["id"], summary="", translation=ZH, appraisal="", category="个人发展",
                     impact=dict(event=0, reading=3, event_reason="词条例句不影响日常安排。", reading_reason="可借助语境理解词义。"),
                     attention="知道就好", quality="正常")
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider):
                self.request.side_effect = None
                self.request.return_value = response({"items": [reply]}, provider)
                rows, _ = ai.curate([item], "", "reader-test", "fixture", provider, include_comments=False)
                payload = self.request.call_args.args[1]
                raw = payload["input"] if provider == "openai" else payload["messages"][-1]["content"]
                supplied, = json.loads(raw)["articles"]
                self.assertEqual(supplied["translation_source"], expected)
                self.assertEqual(supplied["summary"], "")
                self.assertEqual(rows[0]["summary"], expected)
        self.assertEqual(item, before)

    def test_navigation_arrows_and_share_destinations_are_removed_between_paragraphs(self):
        body = "码头上的人把当天的潮位写进航海日志。"
        end = "第二天，船长靠这条记录找到了返航的时间。"
        for noise in ("Read more →", "Continue reading", "上一篇", "下一篇 >", "阅读全文", "返回顶部",
                      "[See the entry >](https://www.merriam-webster.com/dictionary/labile)",
                      "[Share on X](https://x.com/intent/tweet?url=https%3A%2F%2Fexample.org)",
                      "→", "›", "»", ">>>", "↑", "Share this article", "分享到微信",
                      "https://twitter.com/intent/tweet?url=https%3A%2F%2Fexample.org%2Fstory",
                      "https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fexample.org%2Fstory"):
            with self.subTest(noise=noise):
                self.assertEqual(clean_material("\n".join((body, noise, end))), body + "\n" + end)

    def test_inline_controls_do_not_swallow_linked_words_or_quoted_attribution(self):
        body = (
            f'<p>{MEANING} <a href="/read"><b>Read more</b> →</a></p>'
            f'<p>{QUOTE} — Alex Example, <a href="/author"><em>Sample Quarterly</em></a>, 18 Sept. 2025'
            '<a href="/share">Share this article</a></p>'
            f'<p>{HISTORY}</p>')
        expected = "\n".join((MEANING, QUOTE + " " + CREDIT, HISTORY))
        self.assertEqual(clean_material(body), expected)
        self.assertEqual(extract_article_html("<article>" + body + "</article>")[0], expected)

    def test_inline_dictionary_entry_action_disappears_between_real_sentences(self):
        link = '<a href="https://www.merriam-webster.com/dictionary/labile">See the entry &gt;</a>'
        value = f"<p>{MEANING} {link} {HISTORY}</p>"
        expected = MEANING + " " + HISTORY
        self.assertEqual(clean_material(value, article()), expected)
        self.assertEqual(extract_article_html("<article>" + value + "</article>")[0], expected)

    def test_normal_questions_slashes_urls_attribution_and_math_remain_verbatim(self):
        plain = "\n".join(("Did you know?", "The word examples: in a note introduces the next section.",
                           "She asked, “Did you know?” before turning the page.", "你知道吗？他明天就出发。",
                           "作者说，下一篇文章会讲清楚原理。", "Two stops // one trip is the title of the essay.",
                           "Read more widely to understand that line.", "x < 3 and y > 2; 11 // 4 = 2; A → B.",
                           "https://example.org/a//b?word=labile&version=2", CREDIT))
        self.assertEqual(clean_material(plain), plain)
        self.assertEqual(clean_material(plain, article()), plain)
        self.assertEqual(clean_material("// An ordinary code comment"), "// An ordinary code comment")

    def test_teaser_remains_a_teaser_after_removing_the_read_more_link(self):
        source = dict(next(row for row in READING_SOURCES if row["name"].startswith("Beneath")), id=42)
        lead = " ".join(f"The pilot counted {n} ships in the harbor." for n in range(36))
        more = '<p><a href="https://example.org/story">Read more &raquo;</a></p>'
        for full in ("", f"<content:encoded><![CDATA[<p>{lead} The wind died down.</p>]]></content:encoded>"):
            xml = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
                   '<title>The ships</title><link>https://example.org/story</link>'
                   f'<description><![CDATA[<p>{lead}</p>{more}]]></description>{full}</item></channel></rss>')
            row, = parse_rss(xml.encode(), source)
            self.assertNotIn("Read more", source_text(row))
            if full:
                self.assertEqual(row["content_scope"], "source_full_text")
                self.assertIn("The wind died down.", source_text(row))
            else:
                self.assertEqual(row["content_scope"], "source_excerpt")
                self.assertTrue(needs_article_content(row))
                self.assertFalse(needs_article_content(dict(row, article_content=lead + " The wind died down.")))

    def test_podcast_links_and_site_footers(self):
        raw = (f"{MEANING}&#8203;\nPremium Members: PDF Transcript | Quizzes | PhraseCast | Lesson Module\n"
               "Download: Podcast MP3>>>\nThe post Getting started first appeared on Business English Pod.")
        cleaned = clean_material(raw)
        self.assertEqual(cleaned, MEANING)
        self.assertEqual(clean_material(cleaned), cleaned)

    def test_repeated_cleanup_preserves_examples_inside_code_even_in_a_word_entry(self):
        code = "// Keep this comment\nExamples:\nDid you know?\nSee the entry >\ncount = 7 // 2"
        fence = "\x60" * 3
        for wrapped in (f"{fence}text\n{code}\n{fence}", "<pre>" + html.escape(code) + "</pre>"):
            with self.subTest(prefix=wrapped[:8]):
                first = clean_material(PLAIN + "\n" + wrapped + "\nUse \x60a // b\x60 in Python.", article())
                self.assertIn(code, first)
                self.assertIn("Use \x60a // b\x60 in Python.", first)
                self.assertEqual(first.count("See the entry >"), 1)
                self.assertEqual(first.count(EXAMPLE), 1)
                self.assertNotIn("// " + EXAMPLE, first)
                for _ in range(3):
                    again = clean_material(first, article())
                    self.assertEqual(again, first)
                    first = again


if __name__ == "__main__":
    unittest.main()
