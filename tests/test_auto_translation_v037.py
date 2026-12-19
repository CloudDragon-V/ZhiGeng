"""Publication must use the linked story, including its last paragraph."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_rss_hydration_v037 import FEED, LEAD, FULL, news
from test_translation_v034 import APPRAISAL, LONG_BRIEF, response
from zhigeng import ai
from zhigeng.article_content import needs_article_content
from zhigeng.engine import Engine
from zhigeng.reading_policy import cached_translation, english_original, translation_chunks, translation_fields
from zhigeng.store import Store, now_iso


TITLE = "旧货运站改建成阅览室"
IMPACT = dict(event=1, event_reason="新阅览室主要服务当地居民，远程读者受到的影响有限。",
              reading=2, reading_reason="志愿者改造车站的故事适合练习英文新闻阅读。")
TEXT = ("图书馆计划在冬天把旧货运站改为阅览室。志愿者搭起了书架，也修好了漏雨的屋顶。"
        "铁路货运十多年前就已迁走，学生们在去年五月帮忙测量新书架。第一位读者骑车抵达，借走了一本地图集。")


class AutomaticTranslation(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(self.enterContext(TemporaryDirectory())))
        self.store.save_settings(dict(ai_enabled=True, schedule_enabled=False, ai_provider="openai", max_items=3))
        self.engine = Engine(self.store)
        self.row = dict(news(), published_at=now_iso())
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value="fixture"))
        self.page = self.enterContext(patch("zhigeng.engine.fetch_article_content",
            return_value=dict(text=FULL, status="ready", content_scope="source_full_text")))
        self.model = self.enterContext(patch("zhigeng.ai._request_json"))
        self.enterContext(patch.object(self.store, "list_sources", return_value=[dict(FEED, enabled=True)]))
        self.enterContext(patch("zhigeng.engine.fetch_source", return_value=[self.row]))
        self.enterContext(patch("zhigeng.commentary.collect", return_value={"entries":[], "errors":[], "searched_at":now_iso()}))
        self.model.return_value = self.answer(TEXT)

    def answer(self, translation, summary=None):
        values = dict(id=self.row["id"], appraisal=APPRAISAL, impact=IMPACT, translation=translation, title_translation=TITLE)
        if summary:
            values["summary"] = summary
        return response({"items":[values]}, "openai")

    def assert_published(self, digest):
        self.assertEqual(digest["item_ids"], [self.row["id"]])
        item = self.store.get_item(self.row["id"])
        self.assertEqual(english_original(item), FULL)
        self.assertEqual(cached_translation(item, FULL), TEXT)
        self.assertEqual(item["ai_title_translation"], TITLE)
        self.assertFalse(needs_article_content(item))
        self.assertEqual(item["ai_summary"], FULL)
        self.assertEqual(item["ai_comments_status"], "ready")
        self.assertEqual(item["ai_impact"], IMPACT)
        self.assertNotIn("ai_quality", item)
        self.assertEqual(digest["ai_comments_failed"], 0)
        self.model.assert_called_once()
        self.page.assert_called_once()
        payload = self.model.call_args.args[1]
        self.assertEqual(json.loads(payload["input"])["articles"][0]["translation_source"], FULL)
        fields = payload["text"]["format"]["schema"]["properties"]["items"]["items"]
        self.assertEqual(set(fields["required"]), {"id", "title_translation", "translation", "appraisal", "impact"})
        self.assertEqual(set(fields["properties"]), set(fields["required"]))

    def test_before_first_manual_arrival(self):
        seen = []
        def arrival(digest):
            self.assert_published(digest)
            seen.append(digest["id"])
        digest = self.engine.refresh(on_item=arrival)
        self.assertEqual(seen, [digest["id"]])
        self.assert_published(digest)

    def test_scheduled_and_reopened_without_new_requests(self):
        digest = self.engine.refresh("2030-12-13:morning")
        self.assert_published(digest)
        self.engine.ensure_article_summary(self.row["id"])
        self.assert_published(digest)

    def test_legacy_translation_replaced_only_after_real_page_arrives(self):
        item = dict(self.row, ai_summary=LONG_BRIEF, ai_appraisal=APPRAISAL,
                    **translation_fields(LEAD, "旧导语的翻译只对应订阅摘要。"))
        self.store.put_items([item])
        updated = self.engine.ensure_article_summary(item["id"])
        self.assertEqual(cached_translation(updated["item"], FULL), TEXT)
        self.assertEqual(updated["item"]["ai_title_translation"], TITLE)
        self.assertEqual(updated["item"]["ai_summary"], FULL)
        self.assertFalse(cached_translation(updated["item"], LEAD))
        self.engine.ensure_article_summary(item["id"])
        self.model.assert_called_once()
        self.page.assert_called_once()

    def test_missing_tail_is_not_cached_as_a_complete_translation(self):
        body = "\n".join(f"{i}. {FULL}" for i in range(14))
        self.assertGreater(len(list(translation_chunks(body))), 1)
        self.assertEqual("".join("".join(translation_chunks(body)).split()), "".join(body.split()))
        item = dict(self.row, source_content=body, content_scope="source_full_text")
        self.store.put_items([item])
        self.model.side_effect = [self.answer(TEXT * 8, LONG_BRIEF[:280]), ai.AIError("连接中断")]
        ready, _ = self.engine._apply_ai([item], self.store.get_settings(), lambda _: None)
        self.assertEqual(ready, [])
        self.assertEqual(self.model.call_count, 2)
        self.assertFalse(cached_translation(self.store.get_item(item["id"]), body))

    def test_photo_credit_cannot_make_lead_complete(self):
        credited = LEAD + "\n(Image credit: Staff photographer)"
        self.assertTrue(needs_article_content(news(body=credited)))
        self.assertTrue(needs_article_content(dict(self.row, source_content=credited, content_scope="source_full_text")))


if __name__ == "__main__":
    unittest.main()
