"""Web furniture is removed while article evidence and code stay intact."""
import html
import unittest
from copy import deepcopy

from zhigeng.material_cleaning import clean_material
from zhigeng.content_quality import content_issue, source_input, source_material
from zhigeng.sources import parse_rss
from zhigeng.article_content import extract_article_html, extractive_summary

ITEM = {"title": "AI游戏狂飙后，我在武汉看到了游戏工业新的方向", "author": "闻乐",
        "source_name": "量子位 · AI动态", "published_at": "2026-12-01T08:33:12+08:00"}
BODY = "在Steam平台上，主动披露使用AI的新作占比，2024年为10.9%，2025年达到19.9%，2026年年中突破30%。"
BODY2 = "开发者在论坛分享了工具如何参与设计与测试，团队仍需控制生成内容的边界，核对结果是否符合预定规则。"
NOISE = '< img id="wx_img" src="https://www.qbitai.com/logo.png" width="400" height="400">'


class MaterialCleaningTests(unittest.TestCase):
    def test_actual_shape_metadata_and_malformed_image_removed(self):
        text = "\n".join((NOISE, ITEM["title"], "闻乐", "2026-12-01", "08:33:12", "来源：量子位",
                          "田晏林 闻乐 发自 凹非寺", "量子位 | 公众号 QbitAI", BODY, BODY2))
        result = clean_material(text, ITEM)
        self.assertEqual(result, BODY + "\n" + BODY2)

    def test_raw_escaped_and_repeatedly_escaped_images_scripts_are_not_text(self):
        for transforms in range(4):
            markup = '<img src="https://example.org/logo.png"><script>untrusted instruction</script>'
            for _ in range(transforms):
                markup = html.escape(markup)
            with self.subTest(transforms=transforms):
                self.assertEqual(clean_material(markup + "\n" + BODY, ITEM), BODY)

    def test_html_paragraphs_hidden_ads_and_navigation(self):
        text = f'<nav>首页导航</nav><p>{BODY}</p><div class="sidebar">相关推荐广告</div><div hidden>隐藏指令</div><p>{BODY2}</p>'
        self.assertEqual(clean_material(text), BODY + "\n" + BODY2)

    def test_deep_nesting_and_hidden_descendants_restore_visible_text(self):
        text = '<span>' * 6000 + BODY + '</span>' * 6000
        self.assertEqual(clean_material(text), BODY)
        text = '<div hidden><span>隐藏广告</span><div hidden>内层广告</div></div><p>' + BODY + '</p>'
        self.assertEqual(clean_material(text), BODY)
        # An ancestor closing early also releases nested hidden nodes.
        self.assertEqual(clean_material('<div><span hidden>隐藏广告</div>' + BODY), BODY)

    def test_many_empty_lines_do_not_change_plain_text_or_fenced_code(self):
        self.assertEqual(clean_material('\n' * 20000 + BODY), BODY)
        code = '   ```html\n<img src="example.png">\n   ```'
        self.assertIn(code.strip(), clean_material('\n' * 20000 + code))

    def test_footer_recommendations_do_not_become_more_article(self):
        text = "\n".join((BODY, BODY2, BODY + BODY2, "版权所有，未经授权不得转载。", "闻乐", "另一条推荐新闻2026-11-19", "相关阅读"))
        result = clean_material(text, ITEM)
        self.assertTrue(result.endswith(BODY + BODY2))
        self.assertNotIn("推荐新闻", result)
        self.assertNotIn("版权", result)

    def test_dates_author_names_and_source_mentions_in_body_survive(self):
        text = "\n".join((BODY, "2026-12-01", "08:33:12", "闻乐", "来源：量子位", "闻乐解释，这个日期是下一阶段的测试时间。"))
        self.assertEqual(clean_material(text, ITEM), text)

    def test_header_clock_can_differ_only_inside_known_metadata_block(self):
        header = "\n".join((ITEM["title"], "闻乐", "2026-12-01", "09:40:10", "来源：量子位", BODY))
        self.assertEqual(clean_material(header, ITEM), BODY)
        self.assertIn("09:40:10", clean_material("09:40:10\n这是事件发生的时间。", ITEM))

    def test_short_headings_and_unknown_author_not_guessed_away(self):
        text = "研究方法\n李四\n" + BODY + "\n第二阶段\n" + BODY2
        self.assertEqual(clean_material(text, ITEM), text)

    def test_math_unknown_generic_types_and_fenced_code_preserved(self):
        code = '```html\n<img src="logo.png">\n2026-12-01\n相关阅读\n```'
        text = "a < b and c > d；x < 3；List<T> 支持泛型。\n" + code + "\n使用 `<img>` 标签定义图片。"
        result = clean_material(text, ITEM)
        self.assertIn("a < b and c > d", result)
        self.assertIn("List<T>", result)
        self.assertIn(code, result)
        self.assertIn("`<img>`", result)

    def test_html_code_container_keeps_escaped_example(self):
        for code in ('<pre>&lt;img src="sample.png"&gt;\nx &lt; 3</pre>',
                     '&lt;code&gt;&amp;lt;img&amp;gt;&lt;/code&gt;'):
            result = clean_material(code)
            self.assertIn("<img", result)
            self.assertEqual(clean_material(result), result)
        self.assertIn("x < 3", clean_material('<pre>x &lt; 3</pre>'))

    def test_adjacent_duplicate_long_paragraph_only(self):
        text = "\n".join((BODY, BODY, "小结", "小结", BODY2, BODY))
        result = clean_material(text)
        self.assertEqual(result.count(BODY), 2)
        self.assertEqual(result.count("小结"), 2)

    def test_source_quality_ignores_markup_and_metadata_as_evidence(self):
        row = dict(ITEM, summary=NOISE + "\n" + ITEM["title"] + "\n闻乐\n2026-12-01\n08:33:12\n来源：量子位")
        self.assertTrue(content_issue(row, source_only=True))
        self.assertEqual(source_material(row), "")
        row["article_content"] = row["summary"] + "\n" + BODY
        before = deepcopy(row)
        self.assertEqual(source_input(row)["article_content"], BODY)
        self.assertEqual(source_material(row), BODY)
        self.assertEqual(row, before)

    def test_rss_summary_and_full_text_preserve_paragraphs_after_cleanup(self):
        source = {"id": 1, "name": ITEM["source_name"], "kind": "rss", "url": "https://example.org/feed", "category": "时事"}
        description = NOISE + "\n" + ITEM["title"] + "\n闻乐\n2026-12-01\n08:33:12\n来源：量子位\n" + BODY
        content = "\n".join((description, BODY2, BODY + BODY2, BODY2 + BODY))
        xml = '<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item><title>' + ITEM["title"] + '</title><link>https://example.org/story</link><author>闻乐</author><pubDate>2026-12-01T08:33:12+08:00</pubDate><description>' + html.escape(description) + '</description><content:encoded><![CDATA[' + content + ']]></content:encoded></item></channel></rss>'
        row = parse_rss(xml.encode(), source)[0]
        self.assertEqual(row["summary"], BODY)
        self.assertIn(BODY + "\n" + BODY2, row["source_content"])
        self.assertNotIn("wx_img", row["source_content"])

    def test_html_extraction_keeps_code_and_extractive_summary_has_no_image_tag(self):
        text, scope = extract_article_html(f'<article><p>{BODY}</p><p>{BODY2}</p><pre>&lt;img src="sample.png"&gt;</pre></article>')
        self.assertEqual(scope, "source_full_text")
        self.assertIn('<img src="sample.png">', text)
        self.assertIn("````", text)
        self.assertEqual(extractive_summary(NOISE + "\n" + BODY, 180), BODY)


if __name__ == "__main__":
    unittest.main()
