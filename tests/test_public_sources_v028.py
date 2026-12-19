from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng import ai, topic_digest
from zhigeng.assistant_actions import AssistantActionExecutor
from zhigeng.assistant_service import _context_snapshot
from zhigeng.engine import Engine, select_items
from zhigeng.sources import build_item, canonical_url
from zhigeng.store import Store, ORIGINAL_PUBLIC_SOURCES, PUBLIC_SOURCES_KEY, DEFAULT_SOURCES, SHANGHAI, now_iso


def project(source, stars=1500):
    created = (datetime.now(SHANGHAI) - timedelta(days=23)).isoformat()
    item = build_item(source, "studio/vision · 近期高星 · Python", "https://github.com/studio/vision",
                      "该工具从录像提取关键帧，按相机编号和原始时间戳对齐标注。研究人员可以将标注与原始帧配对，重新检查感知算法误差。" +
                      f"累计 {stars} 星。", created)
    return dict(item, github_stars=stars, content_scope="github_project", platform="github")


class PublicSources(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root)
        self.store.save_settings({"ai_enabled": False})
        self.github = next(s for s in self.store.list_sources() if s["kind"] == "github")

    def test_upgrade_preserves_config_and_does_not_resubscribe_or_reclean(self):
        settings = self.store.get_settings()
        with self.store._db() as db:
            db.execute("DELETE FROM sources WHERE id > 13 AND json_extract(data,'$.reading') IS NULL AND json_extract(data,'$.added') IS NULL")
            db.execute("DELETE FROM ui_state WHERE key=?", (PUBLIC_SOURCES_KEY,))
        custom = dict(ORIGINAL_PUBLIC_SOURCES[-1], name="我自己的订阅", enabled=False)
        custom_id = self.store.upsert_source(custom)
        old = self.store.list_sources()
        self.store.set_ui_state("legacy_brief_cleanup_v027", {"applied": True})
        example = project(self.github)
        self.store.put_items([example])
        before = self.store.get_item(example["id"])
        upgraded = Store(self.root)
        self.assertEqual(upgraded.list_sources()[:len(old)], old)
        self.assertEqual(len(upgraded.list_sources()), len(DEFAULT_SOURCES))
        self.assertEqual(len(upgraded.get_ui_state(PUBLIC_SOURCES_KEY)["added_ids"]), len(ORIGINAL_PUBLIC_SOURCES)-1)
        self.assertEqual(upgraded.get_item(example["id"]), before)
        self.assertEqual(upgraded.get_settings(), settings)
        self.assertEqual(upgraded.get_ui_state("legacy_brief_cleanup_v027"), {"applied": True})
        upgraded.delete_source(custom_id)
        self.assertNotIn(custom["url"], [s["url"] for s in Store(self.root).list_sources()])

    def test_large_refresh_first_source_not_lost_and_readme_only_on_selected_projects(self):
        store = self.store
        news = store.list_sources()[0]
        early = project(self.github)
        early["fetched_at"] = "2024-01-01T00:00:00+08:00"
        originals = [build_item(news, f"城市晚报区域图书馆分馆 {i}", f"https://example.org/{i}",
                                "城市图书馆宣布延长周末开放时间，居民和学生可在晚间借阅文献、参加读书活动，首批在十家分馆试行。" * 4,
                                now_iso()) for i in range(1501)]
        def fetch(source):
            return [early] if source["kind"] == "github" else originals
        engine = Engine(store)
        with patch.object(store, "list_sources", return_value=[self.github, news]), \
                patch("zhigeng.engine.fetch_source", side_effect=fetch), \
                patch("zhigeng.github_projects.fetch_github_content", return_value=dict(
                    text=early["summary"] + "\nREADME 摘录\n具体内容包含标注规范和关键帧检查说明。", status="ready",
                    source_url=early["url"], content_scope="github_project")) as readme, \
                patch.object(engine, "_enrich_commentary", return_value=0):
            digest = engine.refresh()
        self.assertNotIn(early["id"], {x["id"] for x in store.all_items()})
        self.assertIn(early["id"], digest["item_ids"])
        self.assertEqual(readme.call_count, 1)
        saved = store.get_item(early["id"])
        prompt = ai.prepare_articles([saved])[0]
        self.assertIn("关键帧检查说明", prompt["summary"])
        self.assertEqual(prompt["content_scope"], "github_project")
        store.set_item_flags(early["id"], saved=True)
        store.put_items([project(self.github, 9999)])
        self.assertEqual(store.get_item(early["id"])["article_content"], saved["article_content"])

    def test_mixed_feed_balances_publishers_and_respects_blocked_projects(self):
        settings = self.store.get_settings()
        feed = self.store.list_sources()[0]
        titles = ["春运铁路线路调整公告", "圆桌会议讨论就业问题", "住房贷款数据公布", "农场种子保育计划",
                  "丝路文物首次展出", "南极考察队记录海底声音", "小镇影展揭幕", "登山队改变路线",
                  "社区食堂延长营业时间", "古代铜镜图录编成", "无人驾驶出租车试点", "儿童图书馆征集绘本"]
        batch = [build_item(dict(feed, id=100+i), t, f"https://example.org/{i}", "信息" * 70, now_iso())
                 for i, t in enumerate(titles)]
        batch[:3] = [dict(item, source_id=2) for item in batch[:3]]
        item = project(self.github)
        selected = select_items([*batch, item], settings, [])
        self.assertIn(item["id"], {x["id"] for x in selected})
        self.assertEqual(len({x["source_id"] for x in selected}), 10)
        settings["blocked_terms"] = ["studio/vision"]
        self.assertNotIn(item["id"], {x["id"] for x in select_items([*batch, item], settings, [])})

    def test_github_topic_survives_full_search_page_and_pause_is_reversible(self):
        item = project(self.github)
        other = self.store.list_sources()[0]
        articles = [dict(build_item(other, f"开发者活动 {i}", f"https://example.org/{i}", "会议报道" * 15, now_iso()),
                         topic_search=True) for i in range(65)]
        with patch.object(self.store, "list_sources", return_value=[self.github]), \
                patch.object(topic_digest, "search_topic", return_value=articles), \
                patch.object(topic_digest, "fetch_source", return_value=[item]):
            rows, *_ = topic_digest.collect_candidates(self.store, "GitHub 近期高星项目", self.store.get_settings(), lambda _: None)
        self.assertEqual(rows[0]["source_article_id"], item["id"])
        executor = AssistantActionExecutor(self.store)
        context = _context_snapshot({}, self.store.get_settings(), self.store)
        result = executor.apply([{"type":"set_source_enabled", "target_id":str(self.github["id"]),
                                  "changes":{"enabled":False}}], context)
        self.assertFalse(next(s for s in self.store.list_sources() if s["kind"]=="github")["enabled"])
        executor.undo(result["undo"])
        self.assertEqual(self.store.list_sources()[self.github["id"] - 1], self.github)

    def test_catalog_urls_do_not_duplicate_each_other_or_retired_sources(self):
        urls = [canonical_url(s["url"]).rstrip("/") for s in DEFAULT_SOURCES]
        self.assertEqual(len(set(urls)), len(urls))
        self.assertFalse(any("zhihu.com" in url for url in urls))
        self.assertEqual(sum(s["kind"] == "github" for s in DEFAULT_SOURCES), 1)
        self.assertEqual(len(_context_snapshot({},self.store.get_settings(),self.store)["sources"]),len(DEFAULT_SOURCES))
        with self.assertRaises(ValueError):
            self.store.upsert_source(dict(self.github,url="https://example.org/trending"))
