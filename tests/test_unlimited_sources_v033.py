"""Exercise full source retention without a live feed, model, or user database."""
from email.message import Message
from html import escape
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.response import addinfourl

from zhigeng import topic_digest
from zhigeng.ai import prepare_articles
from zhigeng.article_content import fetch_article_content
from zhigeng.discussion import _article_context
from zhigeng.sources import BILIBILI_POPULAR, build_item, fetch_source, parse_rss
from zhigeng.store import Store


SOURCE = dict(id=1, name="Field Notes", kind="rss", category="兴趣探索", url="https://example.org/feed")
URL = "https://example.org/observatory"
TITLE = "Observatory journals"
END = "The final observation records a pale green streak above the eastern hills."


def journal(entries):
    # Distinct sentences keep the cleaner's adjacent-duplicate rule out of this test.
    return " ".join(f"On night {i} the group compared its observations with the previous chart."
                    for i in range(entries)) + " " + END


BODY = journal(420)


def rss(body, *, description_only=False, link=URL):
    fields = (f"<description>{escape(body)}</description>" if description_only else
              f"<description>Field report.</description><content:encoded>{escape(body)}</content:encoded>")
    return (f'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
            f'<title>{TITLE}</title><link>{escape(link)}</link>{fields}</item></channel></rss>').encode()


class UnlimitedSourceText(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("zhigeng.sources.urlopen", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("unexpected model call")))

    def assertBody(self, actual, expected=BODY):
        # Avoid unittest generating a multi-megabyte diff when a former cutoff recurs.
        self.assertEqual(len(actual), len(expected))
        self.assertTrue(actual.endswith(END))
        self.assertTrue(actual == expected, "source changed inside the article")

    def test_over_300k_rss_survives_reopening_and_model_context_is_separate(self):
        body = journal(4500)
        self.assertGreater(len(body), 300_000)
        row, = parse_rss(rss(body), SOURCE)
        self.assertBody(row["source_content"], body)
        self.assertEqual(row["summary"], "Field report.")
        self.assertFalse(row.get("source_content_trimmed"))
        Store(self.root).put_items([row])
        saved = Store(self.root).get_item(row["id"])
        self.assertBody(saved["source_content"], body)
        brief, = prepare_articles([saved])
        discussion = _article_context(saved)
        for request, field, limit in ((brief, "summary", 12000), (discussion, "source_text", 8000)):
            self.assertTrue(request["source_text_truncated"])
            self.assertGreater(len(request[field]), 0)
            self.assertLessEqual(len(request[field]), limit)
            self.assertNotIn(END, json.dumps(request))
        self.assertBody(saved["source_content"], body)

    def test_atom_content_and_rss_description_have_independent_previews(self):
        atom = (f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>{TITLE}</title>'
                f'<link href="{URL}"/><summary>Short lead.</summary>'
                f'<content type="text">{BODY}</content></entry></feed>').encode()
        for data, preview in ((atom, "Short lead."), (rss(BODY, description_only=True), BODY[:1800])):
            with self.subTest(preview=preview[:20]):
                row, = parse_rss(data, SOURCE)
                self.assertEqual(row["summary"], preview)
                self.assertBody(row["source_content"])

    def test_video_description_remains_a_description_without_losing_text(self):
        src = dict(SOURCE, kind="bilibili", url=BILIBILI_POPULAR)
        video = {"bvid": "BV15Q1WzRENh", "title": TITLE, "desc": BODY}
        with patch("zhigeng.sources.fetch_bytes", return_value=json.dumps({"code": 0, "data": {"list": [video]}}).encode()):
            row, = fetch_source(src)
        self.assertEqual(row["content_scope"], "video_description")
        self.assertEqual(row["summary"], BODY[:1800])
        self.assertBody(row["source_content"])

    def test_page_html_jsonld_and_metadata_retain_their_endings(self):
        structured = json.dumps({"@type": "Article", "articleBody": BODY})
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        cases = (
            (f"<article><p>{BODY}</p></article>", "source_full_text"),
            (f'<script type="application/ld+json">{structured}</script>', "source_full_text"),
            (f'<meta property="og:description" content="{BODY}">', "source_summary"),
        )
        for html, scope in cases:
            with self.subTest(page=html[:24]):
                response = addinfourl(BytesIO(html.encode()), headers, URL)
                with patch("zhigeng.article_content.validate_public_url", return_value=URL), \
                     patch("zhigeng.article_content._open_article", return_value=response):
                    page = fetch_article_content({"url": URL, "title": TITLE})
                self.assertEqual(page["content_scope"], scope)
                self.assertBody(page["text"])
                row = build_item(SOURCE, TITLE, URL, "Field report.")
                store = Store(self.root)
                store.put_items([row])
                store.update_article_content(row["id"], {"article_content": page["text"], "article_content_scope": scope})
                self.assertBody(Store(self.root).get_item(row["id"])["article_content"])

    def test_github_rendered_readme_not_limited_to_five_thousand_characters(self):
        item = dict(source_kind="github", content_scope="github_project",
                    summary="An observation chart tool.", url="https://github.com/example/sky")
        html = f'<article class="markdown-body"><p>{BODY}</p></article>'.encode()
        with patch("zhigeng.sources.fetch_bytes", return_value=html):
            content = fetch_article_content(item)
        self.assertEqual(content["content_scope"], "github_project")
        self.assertTrue(content["text"].endswith(BODY))

    def test_topic_search_rebuilds_identity_without_dropping_source_body(self):
        url = "https://www.bing.com/news/apiclick.aspx?ref=brief&url=https%3A%2F%2Fexample.org%2Fobservatory"
        for description_only in (False, True):
            with self.subTest(description_only=description_only):
                data = rss(BODY, description_only=description_only, link=url)
                with patch("zhigeng.topic_digest.fetch_bytes", return_value=data):
                    row, = topic_digest.search_topic("observatory")
                self.assertEqual(row["url"], URL)
                self.assertTrue(row["topic_search"])
                self.assertBody(row["source_content"])
                with patch("zhigeng.topic_digest.fetch_article_content", side_effect=AssertionError("no refetch")) as fetch:
                    result, = topic_digest.complete_material([row], lambda _: None)
                fetch.assert_not_called()
                self.assertBody(result["source_content"])

    def test_legacy_prefix_completion_keeps_editorial_cache_until_body_changes(self):
        flags = dict(read=True, saved=True, feedback="useful")
        cache = dict(ai_summary="原先的中文解读", ai_appraisal="已保存的评论", ai_comments_status="ready",
                     commentary={"entries": [{"author": "Observer", "summary": "A note."}]})
        for limit in (1800, 6000):
            with self.subTest(limit=limit):
                root = self.root / str(limit)
                full, = parse_rss(rss(BODY, description_only=limit == 1800), SOURCE)
                legacy = build_item(SOURCE, TITLE, URL, full["summary"])
                if limit == 6000:
                    legacy.update(source_content=BODY[:6000], content_scope="source_full_text")
                legacy.update(flags, **cache)
                store = Store(root)
                store.put_items([legacy])
                store.put_items([full])
                saved = Store(root).get_item(full["id"])
                self.assertBody(saved["source_content"])
                for key, value in (flags | cache).items():
                    self.assertEqual(saved.get(key), value, key)

                # A real edit well beyond the unchanged preview and old cap invalidates cached prose.
                changed = BODY.replace("night 250 ", "night 999 ")
                self.assertEqual(changed[:12000], BODY[:12000])
                self.assertNotEqual(changed, BODY)
                updated, = parse_rss(rss(changed, description_only=limit == 1800), SOURCE)
                store.put_items([updated])
                saved = Store(root).get_item(full["id"])
                self.assertBody(saved["source_content"], changed)
                for key in cache:
                    self.assertNotIn(key, saved)
                for key, value in flags.items():
                    self.assertEqual(saved.get(key), value)


if __name__ == "__main__":
    unittest.main()
