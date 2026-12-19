import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from zhigeng import github_projects as github
from zhigeng.ai import prepare_articles
from zhigeng.article_content import ArticleContentError, fetch_article_content, needs_article_content
from zhigeng.content_quality import content_issue
from zhigeng.sources import SourceError, fetch_source, parse_rss

SOURCE = dict(id=14, name="GitHub · 近期高星项目", category="个人发展", kind="github", url=github.GITHUB_URL)
NOW = datetime(2026, 12, 8, 13, tzinfo=timezone.utc)
DESCRIPTION = "A tool that checks data quality rules on CSV files before importing them."
WEEKLY = b'''<article class="Box-row"><a href="/org/tool">repo</a>
    <p>Public data processing tools for reproducible experiments &amp; detailed reports.</p>
    <span itemprop="programmingLanguage">Python</span>
    <a href="/org/tool/stargazers"><svg aria-label="star"></svg>13,310</a>
    <a href="/org/tool/forks">55</a><span>1,102 stars this week</span></article>'''


def repo(name="org/tools", **changes):
    row = dict(full_name=name, description=DESCRIPTION, language="Python", stargazers_count=2345,
               created_at=(NOW - timedelta(days=3)).isoformat(), pushed_at=NOW.isoformat(),
               topics=["quality", "python"], fork=False, archived=False)
    return dict(row, **changes)


def payload(*rows):
    return json.dumps({"items": rows}).encode()


class ProjectTests(unittest.TestCase):
    def test_window_and_full_name_order_filtering(self):
        params = parse_qs(urlsplit(github.search_url(NOW)).query)
        self.assertEqual(params["q"], ["created:>=2026-11-08 stars:>=100 fork:false archived:false"])
        self.assertEqual((params["sort"], params["order"]), (["stars"], ["desc"]))
        rows = github.parse_recent(payload(
            repo("org/early", created_at=(NOW-timedelta(days=30)).isoformat(), stargazers_count=100), repo(),
            repo("org/old", created_at=(NOW-timedelta(days=30, seconds=1)).isoformat()),
            repo("org/new", created_at=(NOW+timedelta(hours=2)).isoformat()),
            repo("org/bad", created_at=None), repo("org/archived", archived=True),
            repo("org/fork", fork=True), repo("org/private", private=True), repo("org/disabled", disabled=True),
            repo("org/quiet", stargazers_count=99), repo("org/bad-count", stargazers_count="12K"),
            repo("org/link", description="https://example.com/very-long-address"), repo("org/empty", description=None),
            repo("ORG/TOOLS"), repo("../.."), repo("org/tool?redirect=abc"), {}, None), SOURCE, NOW)
        self.assertEqual([row["url"] for row in rows], ["https://github.com/org/tools", "https://github.com/org/early"])
        self.assertEqual(rows[0]["github_stars"], 2345)
        self.assertNotIn("github_weekly_stars", rows[0])
        for text in ("累计 2,345 星", "创建于 2026-12-05", "最近推送 2026-12-08", "quality", DESCRIPTION):
            self.assertIn(text, rows[0]["summary"])
        self.assertFalse(content_issue(rows[0], source_only=True))
        self.assertTrue(needs_article_content(rows[0]))

    def test_success_needs_one_public_request(self):
        created = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()
        with patch("zhigeng.sources.fetch_bytes", return_value=payload(repo(created_at=created))) as request:
            rows = fetch_source(SOURCE)
        request.assert_called_once()
        self.assertEqual(rows[0]["github_mode"], "recent")
        self.assertEqual(request.call_args.args[1], {"Accept": "application/vnd.github+json"})

    def test_weekly_fallback_metadata_and_missing_data(self):
        blank = WEEKLY.replace(b"<p>", b"<div>").replace(b"</p>", b"</div>")
        for error in (SourceError("HTTP 403"), b'{"message":"rate limit"}', b"<!doctype html>"):
            with self.subTest(error=error), patch("zhigeng.sources.fetch_bytes", side_effect=[error, blank + WEEKLY + WEEKLY]) as fetch:
                rows = fetch_source(SOURCE)
                self.assertEqual(fetch.call_args.args[0], github.WEEKLY_URL)
                self.assertEqual(len(rows), 1)
                item = rows[0]
                self.assertIn("本周趋势", rows.warning)
                self.assertEqual((item["github_stars"], item["github_weekly_stars"]), (13310, 1102))
                self.assertEqual(item["published_at"], "")
                self.assertNotIn("创建于", item["summary"])
                self.assertIn("本周新增 1,102 星", item["summary"])
                self.assertIn("Python", item["summary"])
                self.assertFalse(content_issue(item, source_only=True))
        with patch("zhigeng.sources.fetch_bytes", return_value=b"<html>Log in</html>"):
            self.assertRaises(SourceError, fetch_source, SOURCE)

    def test_only_rendered_readme_prose_supplements_source(self):
        item = github.parse_recent(payload(repo()), SOURCE, NOW)[0]
        prose = "Check each incoming record against a shared schema. The resulting report can include the column and rejected source row."
        body = f'''<article class="markdown-body entry-content"><img src="https://example.com/badge"/>
            <nav>unrelated links</nav><li><a href="#install">Read installation instructions</a></li>
            <pre><code>example shell command</code></pre>
            <p>1.2k GitHub stars · 23 forks</p><p>{prose}</p></article>'''
        with patch("zhigeng.sources.fetch_bytes", return_value=body.encode()) as fetch:
            content = fetch_article_content(item)
        self.assertEqual(fetch.call_args.args[0], "https://api.github.com/repos/org/tools/readme")
        self.assertEqual(fetch.call_args.kwargs["timeout"], 7)
        self.assertEqual(content["text"], item["summary"] + "\n\nREADME 摘录\n" + prose)
        self.assertEqual(content["content_scope"], "github_project")
        enriched = dict(item, article_content=content["text"])
        self.assertFalse(needs_article_content(enriched))
        prepared = prepare_articles([enriched])[0]
        self.assertEqual(prepared["content_scope"], "github_project")
        self.assertIn(prose, prepared["summary"])

    def test_skip_rss_titles_that_only_contain_decorative_markup(self):
        rss = b"""<rss><channel><item><title><![CDATA[<img src="logo.jpg">]]></title>
            <link>https://example.com/logo</link></item>
            <item><title>Useful update</title><link>https://example.com/real</link></item></channel></rss>"""
        self.assertEqual([r["title"] for r in parse_rss(rss, dict(SOURCE, kind="rss"))], ["Useful update"])

    def test_invalid_urls_and_unavailable_readme(self):
        with patch("zhigeng.sources.fetch_bytes") as request:
            self.assertRaises(SourceError, fetch_source, dict(SOURCE, url="https://example.com"))
            for bad in ("org/tool", "https://github.com/org/..", "https://github.com.evil.example/org/tool"):
                self.assertRaises(ArticleContentError, github.fetch_readme, dict(source_kind="github", url=bad))
            request.assert_not_called()
        item = github.parse_recent(payload(repo()), SOURCE, NOW)[0]
        for error in [SourceError("HTTP 404"), b"<html>No docs</html>"]:
            with patch("zhigeng.sources.fetch_bytes", side_effect=[error]):
                self.assertRaises(ArticleContentError, github.fetch_github_content, item)
        self.assertIn(DESCRIPTION, item["summary"])


if __name__ == "__main__":
    unittest.main()
