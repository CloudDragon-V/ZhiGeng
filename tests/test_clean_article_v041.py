"""The same evidence reaches saved articles, fresh feeds and AI inputs."""
from copy import deepcopy
import unittest

from zhigeng.content_quality import source_input
from zhigeng.material_cleaning import clean_material
from zhigeng.reading_policy import source_length, source_text
from zhigeng.sources import parse_rss


PROMO = """✨ 示例作者 · 社区 KOL，粉丝 2 万
📚 曾出版过一本关于测试工具的小册子。
🔗 更多内容请关注示例频道，推广合作请留言。
example.org/s/X9v"""
ARTICLE = """一、先给结论
某个 ADE 可以同时展示多条任务的进展和各自的代码变更。
二、工作目录
worktree 隔离工作目录，进程权限、凭据和网络仍可能共享。"""
NOTES = """五、信息来源与持续验证
资料与数据截至 2026 年 12 月 16 日。
Warp 2.0 发布文，2025-06-24
T3 Code 文档与仓库
持续验证：
后续追踪下载量和发布节奏。"""


class CleanArticle(unittest.TestCase):
    def test_promo_and_reference_appendix_never_change_the_actual_short_body(self):
        raw = "\n".join((PROMO, ARTICLE, NOTES))
        item = dict(title="ADE 工具全景", article_content=raw, content_scope="source_full_text")
        old = deepcopy(item)
        self.assertEqual(source_text(item), ARTICLE)
        self.assertEqual(source_input(item)["article_content"], ARTICLE)
        self.assertEqual(source_length(item), len("".join(ARTICLE.split())))
        self.assertEqual(clean_material(clean_material(raw)), ARTICLE)
        self.assertEqual(item, old)

    def test_fresh_feed_with_author_box_and_rows(self):
        source = dict(id=1, name="技术周刊", kind="rss", category="个人发展", url="https://example.org/feed")
        table = ("<table><tr><th>工具</th>\n<th>运行位置</th></tr>"
                 "<tr><td><a href='/app'>A</a></td> <td><p>本机</p></td></tr>"
                 "<tr><td>B</td><td>云端</td></tr></table>")
        xml = ('<rss><channel><item><title>项目差异</title><link>https://example.org/story</link>'
               '<description><![CDATA[<div class="author-bio">主页宣传</div><p>'
               + ARTICLE + '</p>' + table + ']]></description></item></channel></rss>')
        row, = parse_rss(xml.encode(), source)
        expected = ARTICLE + "\n工具 ｜ 运行位置\nA ｜ 本机\nB ｜ 云端"
        self.assertEqual(row["summary"], expected)
        self.assertEqual(clean_material(expected), expected)

    def test_short_notice_has_no_metadata_or_marketing_links(self):
        body = "周三起，校车首班车提前十分钟。"
        page = ("作者：校园编辑部\n发布时间：2026-12-18 07:20\n预计阅读 1 分钟\n"
                + body + "\n商务合作：详见个人页面\nhttps://example.org/ads")
        self.assertEqual(clean_material(page), body)
        self.assertEqual(clean_material(PROMO), "")

    def test_bibliography_does_not_erase_a_later_section(self):
        page = "调查记录见文献 [1]。\n参考文献\n[1] 2025 年工作记录\n三、测量结果\n雨量达到 20 毫米。"
        self.assertEqual(clean_material(page), "调查记录见文献 [1]。\n三、测量结果\n雨量达到 20 毫米。")

    def test_english_author_bio_and_reference_list(self):
        body = "The ferry will depart at noon from the north pier."
        page = ("About the author\nJo is a writer based in London.\nFollow me on social media.\n"
                + body + "\n## References\n[1] Port timetable, 2024.\nhttps://example.org/news")
        self.assertEqual(clean_material(page), body)

    def test_regular_technical_body_quotes_dates_and_urls_remain(self):
        body = ("持续验证\n信息来源\n数据来源是公开文档。引用 [1] 不应删除。\n2026-12-16\n"
                "工程师解释如何识别推广合作和作者简介。\nAPI 地址\nhttps://example.org/s/X9v\n"
                "References\nThe compiler checks each shared reference before it expires.\n"
                "— Jane Doe, The Journal, 2024\nFollow me on the trail to the harbor.\n"
                "~~~text\n参考资料\n[1] 示例\n更多请关注作者\n~~~")
        self.assertEqual(clean_material(body), body)
        self.assertEqual(clean_material(clean_material(body)), body)
