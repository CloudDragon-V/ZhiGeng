from copy import deepcopy
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from zhigeng import commentary
from zhigeng.engine import Engine
from zhigeng.sources import build_item, SourceError
from zhigeng.store import Store, now_iso, SHANGHAI


def article():
    return build_item({"id": 1, "name": "新闻台", "category": "时事"},
                      "美团 CEO 王兴谈外卖行业拐点：补贴趋于理性", "https://example.org/original",
                      "测试报道记录了美团电话会对外卖行业竞争与补贴变化的讨论，介绍商家参与活动的条件、用户获得优惠的方式，以及不同城市的配送安排。报道同时列出与上个季度的变化，说明补贴调整涉及哪些订单和商家。" * 2, now_iso())


def entry(**patches):
    result = {"title": "美团外卖行业拐点：为何补贴发生变化", "url": "https://analysis.example/report",
              "summary": "评论作者讨论了补贴变化。", "author": "张某", "source": "观察报",
              "published_at": now_iso(), "kind": "媒体解读"}
    result.update(patches)
    return result


class CommentaryParsingTests(unittest.TestCase):
    def test_rss_uses_real_title_publisher_and_no_invented_excerpt(self):
        rss = '<rss><channel><item><title>美团外卖行业拐点解读 - 观察报</title><link>https://news.google.com/rss/articles/real</link><source>观察报</source><description>&lt;a&gt;美团外卖行业拐点解读&lt;/a&gt; 观察报</description></item></channel></rss>'
        row = commentary.parse_news_rss(rss.encode())[0]
        self.assertEqual(row["title"], "美团外卖行业拐点解读")
        self.assertEqual(row["source"], "观察报")
        self.assertEqual(row["author"], "")
        self.assertEqual(row["summary"], "")
        self.assertEqual(row["kind"], "媒体解读")
        self.assertEqual(row["url"], "https://news.google.com/rss/articles/real")

    def test_rejects_html_entities_and_unsafe_urls(self):
        for data in (b'<html>login</html>', b'<!DOCTYPE rss><rss/>', b'bad xml'):
            with self.assertRaises(SourceError):
                commentary.parse_news_rss(data)
        self.assertEqual(commentary.parse_news_rss(b'<rss><channel><item><title>title</title><link>file:///secret</link></item></channel></rss>'), [])



    def test_relevance_filters_off_topic_old_future_original_and_duplicate(self):
        item = article()
        old = (datetime.now(SHANGHAI) - timedelta(days=80)).isoformat()
        future = (datetime.now(SHANGHAI) + timedelta(days=3)).isoformat()
        rows = [entry(), entry(), entry(title="如何模仿豆包说话", url="https://x.example/a"),
                entry(published_at=old, url="https://x.example/old"), entry(published_at=future, url="https://x.example/future"),
                entry(title=item["title"], url="https://x.example/reprint"), entry(url=item["url"])]
        result = commentary.select_entries(item, rows)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["author"], "张某")

    def test_no_opinion_label_for_ordinary_report(self):
        self.assertEqual(commentary.classify_entry("美团外卖行业收入增长", "https://news.example/1"), "相关报道")
        self.assertEqual(commentary.classify_entry("美团回应外卖行业竞争", "https://news.example/2"), "当事方表态")

    def test_similar_headlines_with_different_mission_or_version_are_excluded(self):
        item = dict(article(), title="中国成功发射遥感五十号04星")
        rows = [entry(title="中国成功发射遥感五十一号07-09星"), entry(title="专家解读遥感五十号04星发射", url="https://launch.example/real")]
        self.assertEqual([r["url"] for r in commentary.select_entries(item, rows)], ["https://launch.example/real"])
        jep = dict(article(), title="JEP 543在JDK 28中正式定稿结构化并发功能")
        self.assertEqual(commentary.select_entries(jep, [entry(title="JEP 123在JDK 21中正式定稿结构化并发功能")]), [])
        self.assertFalse(commentary.related(article()["title"], "美团 CEO 王兴谈人工智能：降低开支"))
        gpt = dict(article(), title="OpenAI发布GPT-6.2模型，代码能力提升")
        self.assertEqual(commentary.select_entries(gpt, [entry(title="OpenAI发布GPT-5.2模型，代码能力提升")]), [])

    def test_native_video_comments_keep_authors_and_individual_reply_links(self):
        item = dict(article(), platform="bilibili", platform_id="123", url="https://www.bilibili.com/video/BV1test")
        payload = {"code": 0, "data": {"replies": [{"rpid": n, "ctime": 1795760000, "member": {"uname": f"用户{n}"}, "content": {"message": f"真实评论{n}"}} for n in range(1, 5)]}}
        with patch("zhigeng.commentary.fetch_bytes", return_value=json.dumps(payload).encode()) as fetch, patch("zhigeng.commentary.search_news") as external:
            result = commentary.collect(item, [])
        external.assert_not_called()
        self.assertEqual(len(result["entries"]), 4)
        self.assertEqual(result["entries"][0]["author"], "用户1")
        self.assertEqual(result["entries"][0]["kind"], "B站评论")
        self.assertTrue(result["entries"][0]["url"].endswith("#reply1"))
        self.assertIn("oid=123", fetch.call_args.args[0])
        bad = dict(result["entries"][0], url="https://evil.example/#reply1")
        self.assertEqual(commentary.select_entries(item, [bad]), [])

    def test_appointment_template_does_not_match_another_person_or_province(self):
        title = "信长星当选中共江苏省委书记"
        for other in ("甘肃省委常委张晓强，当选兰州市委书记", "李某当选江苏省委书记", "信长星当选甘肃省委书记"):
            self.assertFalse(commentary.related(title, other), other)
        self.assertTrue(commentary.related(title, "信长星当选江苏省委书记：新一届班子名单公布"))
        item = dict(article(), title=title)
        self.assertEqual(commentary.select_entries(item, [entry(title="甘肃省委常委张晓强，当选兰州市委书记")]), [])

    def test_core_event_survives_long_subtitle_without_matching_same_actor_other_event(self):
        title = "美团 CEO 王兴谈外卖行业拐点：客单价同比明显回升，行业补贴趋于理性"
        self.assertTrue(commentary.related(title, "美团电话会：王兴复盘美团优选重大错误，外卖竞争迎来拐点、四季度UE将明显改善"))
        self.assertFalse(commentary.related(title, "美团CEO王兴谈人工智能：降低开支"))

    def test_old_matching_strategy_cache_is_expired(self):
        old = {"searched_at": now_iso(), "entries": [entry()], "errors": []}
        self.assertFalse(commentary.cache_fresh(old))
        self.assertFalse(commentary.cache_fresh(dict(old, commentary_match_version=1)))
        self.assertTrue(commentary.cache_fresh(dict(old, commentary_match_version=commentary.COMMENTARY_MATCH_VERSION)))

    def test_search_sends_only_title_not_profile_or_article_body(self):
        item = dict(article(), summary="private body must not be sent", content="private original")
        with patch("zhigeng.commentary.fetch_bytes", return_value=b'<rss/>') as network:
            commentary.search_news(item, timeout=3)
        url = network.call_args.args[0]
        self.assertNotIn("private", url)
        self.assertTrue(url.startswith("https://news.google.com/rss/search?"))
        self.assertEqual(network.call_args.kwargs["timeout"], 3)

    def test_deadline_prevents_queued_network_and_failures_are_not_success(self):
        with patch("zhigeng.commentary.search_news") as news:
            result = commentary.collect(article(), [], deadline=time.monotonic() - 1)
        news.assert_not_called()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["entries"], [])
        self.assertEqual(len(result["errors"]), 1)

    def test_no_key_still_searches_and_errors_hide_raw_exception(self):
        with patch("zhigeng.commentary.search_news", return_value=[entry()]) as news:
            result = commentary.collect(article(), [])
        self.assertEqual(result["status"], "ready")
        news.assert_called_once()
        with patch("zhigeng.commentary.search_news", side_effect=OSError("secret-password")):
            failure = commentary.collect(article(), [])
        self.assertNotIn("secret-password", str(failure))
        self.assertEqual(failure["status"], "partial")


class CommentaryEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.engine = Engine(self.store)
        self.item = article()
        self.store.put_items([self.item])
        secret = patch("zhigeng.credentials.get_secret", return_value="")
        secret.start()
        self.addCleanup(secret.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_defaults_enable_model_api(self):
        self.assertTrue(self.store.get_settings()["ai_enabled"])

    def test_cache_no_network_and_no_model_calls_then_force_refresh(self):
        with patch("zhigeng.commentary.search_news", return_value=[entry()]) as news:
            result = self.engine.find_commentary(self.item["id"])
            again = self.engine.find_commentary(self.item["id"])
            self.assertTrue(again["cached"])
            self.assertEqual(news.call_count, 1)
            self.engine.find_commentary(self.item["id"], force=True)
            self.assertEqual(news.call_count, 2)
        self.assertEqual(self.store.stats()["ai_calls_today"], 0)
        self.assertEqual(self.store.get_item(self.item["id"])["commentary"]["entries"], result["entries"])

    def test_failed_refresh_keeps_existing_comments_and_reading_state(self):
        with patch("zhigeng.commentary.search_news", return_value=[entry()]):
            first = self.engine.find_commentary(self.item["id"])
        self.store.set_item_flags(self.item["id"], saved=True, read=True)
        with patch("zhigeng.commentary.search_news", side_effect=SourceError("down")):
            second = self.engine.find_commentary(self.item["id"], force=True)
        self.assertEqual(second["entries"], first["entries"])
        self.assertTrue(second["retained_cache"])
        self.assertEqual(second["status"], "partial")
        self.assertTrue(self.store.get_item(self.item["id"])["saved"])

    def test_refetch_preserves_cache_only_for_unchanged_content(self):
        with patch("zhigeng.commentary.search_news", return_value=[entry()]):
            self.engine.find_commentary(self.item["id"])
        self.store.put_items([self.item])
        self.assertIn("commentary", self.store.get_item(self.item["id"]))
        self.store.put_items([dict(self.item, summary="changed")])
        self.assertNotIn("commentary", self.store.get_item(self.item["id"]))
        with self.assertRaises(ValueError):
            self.store.save_commentary(self.item["id"], {}, expected_item=self.item)

    def test_digest_refresh_automatically_finds_comments(self):
        self.store.save_settings({"ai_enabled": False})
        with patch("zhigeng.engine.fetch_source", return_value=[self.item]), patch("zhigeng.commentary.search_news", return_value=[entry()]) as search:
            result = self.engine.refresh()
        self.assertIn(self.item["id"], result["item_ids"])
        self.assertEqual(result["commentary_items"], 1)
        search.assert_called_once()
        self.assertTrue(self.store.get_item(self.item["id"])["commentary"]["entries"])


if __name__ == "__main__":
    unittest.main()
