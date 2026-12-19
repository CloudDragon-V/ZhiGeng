import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from zhigeng.content_quality import content_issue, is_roundup, source_material, source_input, split_roundup
from zhigeng.article_content import needs_article_content
from zhigeng.engine import Engine
from zhigeng.sources import build_item
from zhigeng.store import Store, now_iso
from zhigeng import topic_digest

SOURCE = {"id": 1, "name": "测试来源", "kind": "rss", "url": "https://example.org/feed", "category": "时事", "enabled": True}
TITLE = "A社否认Claude破坏用户项目：只是谨慎；全球最大计算机博物馆开幕；愤怒的小鸟年底归来 - 知乎"
BODY = "该博物馆公布了开馆安排，展区包括计算机实物、软件档案和互动演示。馆方提供面向学生的讲解课程，参观者可以预约参观不同年代的设备。"


def item(title="计算机博物馆公布开馆安排", summary=BODY):
    return build_item(SOURCE, title, "https://example.org/article", summary, now_iso())


class ContentQualityTests(unittest.TestCase):
    def test_legacy_mismatched_roundup_with_ai_text_is_not_single_story(self):
        row = dict(item(TITLE, BODY * 6), platform="zhihu", ai_summary=BODY, url="https://zhuanlan.zhihu.com/p/123")
        self.assertTrue(is_roundup(row))
        self.assertTrue(content_issue(row))
        self.assertEqual(split_roundup(row), [])

    def test_long_title_echo_and_generic_search_metadata_are_not_content(self):
        title = "研发团队发布新的实验设备和测量方案并公布后续开放安排"
        for summary in (title * 5, "知乎，中文互联网高质量的问答社区和创作者聚集的原创内容平台，与世界分享你的知识、经验和见解。", "查看原文"):
            row = item(title, summary)
            self.assertTrue(content_issue(row))
            self.assertTrue(needs_article_content(row))
        self.assertFalse(content_issue(item()))
        self.assertFalse(is_roundup(item("新工具如何改变协作：使用限制；未来计划")))

    def test_cached_ai_does_not_replace_missing_source_evidence(self):
        row = dict(item(summary="查看原文"), ai_summary=BODY)
        self.assertFalse(content_issue(row))
        self.assertTrue(content_issue(row, source_only=True))
        self.assertTrue(needs_article_content(row))

    def test_bad_cached_body_cannot_mask_valid_source_excerpt_for_model(self):
        row = dict(item(), article_content="点击查看原文", article_summary="只是一个索引")
        ready = source_input(row)
        self.assertNotIn("article_content", ready)
        self.assertNotIn("article_summary", ready)
        self.assertEqual(ready["summary"], BODY)
        self.assertEqual(row["article_content"], "点击查看原文")

    def test_split_requires_matching_sections_and_keeps_each_body_isolated(self):
        titles = ["计算机博物馆公布开馆日期", "机器人公司发布新型号设备", "经典游戏公布重新发行计划"]
        bodies = [BODY, "机器人公司发布一款用于仓库搬运的新设备，公布了负载和续航规格。试点客户可以预约测试，厂商提供维护培训和现场安装服务。", "游戏公司公布经典作品的重新发行日期，并介绍支持的平台与操作方式。玩家可以使用本地存档，新增关卡将随正式版本一起提供。"]
        material = "\n".join(f"{title}\n{body}" for title, body in zip(titles, bodies))
        row = dict(item("；".join(titles), material), article_content=material)
        split = split_roundup(row)
        self.assertEqual(len(split), 3)
        for result, title, body in zip(split, titles, bodies):
            self.assertEqual(result["title"], title)
            self.assertEqual(source_material(result), body)
            self.assertFalse(content_issue(result, source_only=True))
            self.assertNotIn("；".join(titles), result["article_content"])
        self.assertEqual(split_roundup(dict(row, summary=BODY * 5, article_content="")), [])
        mixed = dict(row, article_content=material.replace(bodies[0], bodies[0] + "\n# 另一个未列出的新闻\n" + bodies[1]))
        self.assertNotIn(titles[0], [part["title"] for part in split_roundup(mixed)])


class ContentPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        for source in self.store.list_sources():
            self.store.delete_source(source["id"])
        self.store.upsert_source(dict(SOURCE, id=None))
        self.engine = Engine(self.store)
        for name, kwargs in (("zhigeng.engine.Engine._enrich_commentary", {"return_value": 0}),
                             ("zhigeng.credentials.get_secret", {"return_value": "test-key"})):
            handle = patch(name, **kwargs)
            handle.start()
            self.addCleanup(handle.stop)

    def test_empty_roundup_is_not_published_or_sent_to_curation(self):
        row = item(TITLE, BODY)
        with patch("zhigeng.engine.fetch_source", return_value=[row]), patch("zhigeng.engine.fetch_article_content", side_effect=RuntimeError("no body")), patch("zhigeng.ai.curate") as ai:
            result = self.engine.refresh(only_new=True)
        self.assertEqual(result["item_ids"], [])
        self.assertFalse(result["id"])
        self.assertIn("合集", result["summary"])
        ai.assert_not_called()

    def test_single_story_gets_source_body_before_ai_and_retains_source_on_rejection(self):
        row = item(summary="只取得简短索引")
        generic = {"id": row["id"], "summary": "涉及科技，可按当前需要了解。", "category": "时事",
                   "attention": "知道就好", "quality": "正常", "appraisal": "具体判断"}
        with patch("zhigeng.engine.fetch_source", return_value=[row]), patch("zhigeng.engine.fetch_article_content", return_value={"text": BODY, "status": "ready"}) as fetched, patch("zhigeng.ai.curate", return_value=([generic], {})) as model:
            result = self.engine.refresh()
        fetched.assert_called_once()
        model.assert_called_once()
        self.assertEqual(model.call_args.args[0][0]["article_content"], BODY)
        self.assertEqual(result["item_ids"], [])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["ai_generation_failed"], 1)
        self.assertEqual(self.store.list_brief_items(), [])
        saved = self.store.get_item(row["id"])
        self.assertEqual(saved["article_summary"], BODY)
        self.assertEqual(source_material(saved), BODY)
        self.assertNotIn("ai_summary", saved)
        self.assertNotIn("ai_appraisal", saved)
        self.assertEqual(saved["summary_edit_status"], "failed")

    def test_legacy_bad_summary_never_reports_ready_or_reactivates_retired_source(self):
        row = dict(item(TITLE, BODY), platform="zhihu", url="https://zhuanlan.zhihu.com/p/123", ai_summary=BODY)
        self.store.put_items([row])
        before = self.store.get_item(row["id"])
        with patch("zhigeng.engine.fetch_article_content") as fetch, patch("zhigeng.ai.curate") as ai:
            result = self.engine.ensure_article_summary(row["id"], force=True)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("合集", result["message"])
        fetch.assert_not_called()
        ai.assert_not_called()
        self.assertEqual(self.store.get_item(row["id"]), before)

    def test_topic_completion_drops_roundup_and_keeps_hydrated_report(self):
        bad = item(TITLE, BODY)
        good = dict(item(summary="标题索引"), id="other")
        with patch("zhigeng.topic_digest.fetch_article_content", return_value={"text": BODY, "status": "ready"}):
            rows = topic_digest.complete_material([bad, good], lambda _: None)
        self.assertEqual([row["id"] for row in rows], ["other"])

    def test_fetched_index_does_not_replace_concrete_cached_excerpt(self):
        row = item()
        self.store.put_items([row])
        with patch("zhigeng.engine.fetch_article_content", return_value={"text": row["title"] * 5, "status": "ready"}):
            _, report = self.engine._complete_article_material([row], lambda _: None, force=True)
        self.assertEqual(report["succeeded"], [])
        saved = self.store.get_item(row["id"])
        self.assertNotIn("article_content", saved)
        self.assertEqual(saved["summary"], BODY)


if __name__ == "__main__":
    unittest.main()
