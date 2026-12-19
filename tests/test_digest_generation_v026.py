"""Preserve short originals, condense long bodies, and prepare five comments before delivery."""
import json
import unittest
from unittest.mock import patch

from zhigeng import ai, topic_digest
from zhigeng.appraisal import has_complete_appraisal
from zhigeng.reading_policy import brief_length, has_complete_brief
from brief_fixture_v026 import LONG_BRIEF
import test_appraisal_style_v014 as fixture


DIGEST = (
    "粮食从收进仓库到分发给居民，往往经过好几双手。交接时最容易混淆的是数量和单位。把一批谷物的来处、存放地点、领用时间和经手人写进同一份账本，接班人就可以核对余量，查明差额出在哪一环。\n"
    "记录还能把几次交易放到一起比较。先确认两次清点用的是同一种量器，覆盖同一片仓区，再看库存增减，才分得清是粮食的实际数量变了，还是记账方式有了变化。实验日志也靠这些细节让后来的人复核结果。\n"
    "神话中的面包和酒留下了人们对日常主粮的想象，账目里的数量和税收则保留着城市运转的痕迹。把两类材料放到一处看，能追踪谷物怎样进入人们的生活，也能看到早期文字在日常管理中承担的具体工作。"
)


def answer(body=DIGEST, appraisal=fixture.APPRAISAL, id_="one"):
    return dict(id=id_, summary=body, appraisal=appraisal, impact=fixture.IMPACT,
                category="时事", attention="知道就好", quality="正常")


class SourceAwareDelivery(unittest.TestCase):
    def test_length_is_body_only_and_excludes_whitespace(self):
        source = [{"id": "one", "article_content": LONG_BRIEF}]
        for body in ("事" * 119, "事 " * 119, "事" * 701, ""):
            with self.subTest(size=len(body)), self.assertRaises(ai.AIError):
                ai.validate_result({"items": [answer(body)]}, source)
        for size in (120, 300, 700):
            result = ai.validate_result({"items": [answer("事\n" * size)]}, source)
            self.assertEqual(brief_length(result[0]["summary"]), size)

    def test_incomplete_duplicate_or_missing_comments_block_delivery(self):
        source = [{"id": "one", "summary": fixture.MATERIAL}]
        four = fixture.APPRAISAL.rsplit("\n\n", 1)[0]
        six = fixture.APPRAISAL + "\n\n6. 额外添加的段落没有按五条评论的格式整理，不应当混入阅读界面。"
        for appraisal in ("", four, six, "一个很长的评论内容仍然只算一条有效评论。", "\n".join(f"{i}. 同一件事被重新说了一遍并没有任何新的分析。" for i in range(1, 6))):
            payload = {"items": [answer(appraisal=appraisal)]}
            with self.subTest(appraisal=appraisal), self.assertRaises(ai.AIError):
                ai.validate_result(payload, source)
            row, = ai.validate_result(payload, source, include_comments=False)
            self.assertEqual(row["summary"], fixture.MATERIAL)
            self.assertFalse(row["appraisal"])

    def test_short_original_survives_empty_or_rewritten_model_output(self):
        for source in (fixture.MATERIAL, "谷物 " * 499 + "账", "谷物 " * 499 + "账本"):
            with self.subTest(size=brief_length(source)):
                row = dict(id="one", title="谷物记录与协作", summary=source)
                prepared = ai.prepare_articles([row])[0]
                self.assertEqual(prepared["summary_mode"], "original")
                self.assertIn("原文", prepared["length_hint"])
                for body in ("", DIGEST, LONG_BRIEF):
                    result = ai.validate_result({"items": [answer(body)]}, [row])[0]
                    self.assertEqual(result["summary"], source)
                    self.assertTrue(has_complete_appraisal(result["appraisal"]))
                    self.assertNotIn("quality", result)
                    self.assertNotIn("attention", result)
                    self.assertEqual(ai.edited_summary(body, row), (source, True))

    def test_long_article_requires_a_shorter_edited_digest(self):
        for source in ("谷物 " * 500 + "账", LONG_BRIEF):
            row = dict(id="one", title="谷物记录与协作", article_content=source)
            self.assertEqual(ai.prepare_articles([row])[0]["summary_mode"], "ai")
            result = ai.validate_result({"items": [answer()]}, [row])[0]
            self.assertEqual(result["summary"], DIGEST)
            self.assertLess(brief_length(DIGEST), brief_length(source))
            self.assertEqual(ai.edited_summary(DIGEST, row), (DIGEST, True))

    def test_copied_long_source_cannot_become_completed_brief(self):
        row = dict(id="one", title="完整材料", article_content=LONG_BRIEF)
        self.assertEqual(ai.edited_summary(LONG_BRIEF, row), ("", False))
        copied = "\n".join(LONG_BRIEF.splitlines()[:3])
        self.assertTrue(has_complete_brief(copied, row))
        self.assertEqual(ai.edited_summary(copied, row), ("", False))

    def test_both_providers_publish_body_and_comments_before_feed_exposure(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), fixture.environment(provider) as (store, engine, row, request):
                save = store.save_digest
                def check_then_save(digest):
                    self.assertEqual(store.list_brief_items(), [])
                    self.assertEqual(digest["generation_mode"], "ai")
                    for id_ in digest["item_ids"]:
                        item = store.get_item(id_)
                        self.assertEqual(item["ai_summary"], row["summary"])
                        self.assertTrue(has_complete_brief(item["ai_summary"], item))
                        self.assertTrue(has_complete_appraisal(item["ai_appraisal"]))
                        self.assertEqual(item["ai_impact"], fixture.IMPACT)
                        self.assertNotIn("ai_attention", item)
                        self.assertNotIn("ai_quality", item)
                        self.assertEqual(item["summary_edit_version"], 2)
                    save(digest)
                with patch.object(store, "save_digest", side_effect=check_then_save):
                    digest = engine.refresh()
                self.assertEqual(digest["status"], "ready")
                self.assertEqual(digest["ai_comments_failed"], 0)
                self.assertEqual(len(store.list_brief_items()), 1)
                self.assertTrue(engine.ensure_inline_comments(row["id"])["cached"])
                engine.ensure_article_summary(row["id"])
                request.assert_called_once()
                body = request.call_args.args[1]
                instructions = body["messages"][0]["content"] if provider == "deepseek" else body["instructions"]
                self.assertIn(ai.APPRAISAL_STYLE_INSTRUCTIONS, instructions)
                self.assertNotIn(ai.SUMMARY_EDITORIAL_INSTRUCTIONS, instructions)

    def test_each_article_has_own_request_budget_and_ledger(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), fixture.environment(provider) as (store, engine, row, request):
                rows = [dict(row, id=f"article-{i}", title=f"谷物协作记录{i}", url=f"https://example.org/{i}") for i in range(3)]
                rows[1]["article_content"] = LONG_BRIEF
                store.put_items(rows)
                with patch.object(fixture, "LONG_BRIEF", DIGEST):
                    completed, _ = engine._apply_ai(rows, store.get_settings(), lambda _: None)
                self.assertEqual(len(completed), 3)
                self.assertEqual([record["id"] for record in completed], [row["id"] for row in rows])
                self.assertEqual([record["ai_summary"] for record in completed], [row["summary"], DIGEST, row["summary"]])
                self.assertTrue(all(has_complete_appraisal(record["ai_appraisal"]) for record in completed))
                self.assertTrue(all(record["ai_impact"] == fixture.IMPACT for record in completed))
                self.assertEqual(request.call_count, 3)
                for index, call in enumerate(request.call_args_list):
                    body = call.args[1]
                    supplied = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
                    self.assertEqual(len(supplied["articles"]), 1)
                    self.assertEqual(supplied["articles"][0]["id"], rows[index]["id"])
                    if provider == "deepseek":
                        schema_line = body["messages"][0]["content"].splitlines()[-1]
                        schema = json.loads(schema_line[schema_line.index("{"):])
                    else:
                        schema = body["text"]["format"]["schema"]
                    fields = schema["properties"]["items"]["items"]
                    expected = {"id", "appraisal", "impact"}
                    if index == 1:
                        expected.add("summary")
                    self.assertEqual(set(fields["required"]), expected)
                    self.assertEqual(set(fields["properties"]), set(fields["required"]))
                    self.assertEqual(body["max_tokens" if provider == "deepseek" else "max_output_tokens"], 6000)
                with store._db() as db:
                    self.assertEqual(db.execute("SELECT status FROM ai_calls").fetchall(), [("completed",)] * 3)

    def test_failed_generation_keeps_raw_history_out_of_feed(self):
        with fixture.environment("openai") as (store, engine, row, request):
            with patch.object(fixture, "APPRAISAL", "只有一条评议，没有达到本期交付条件。"):
                digest = engine.refresh()
            self.assertEqual(digest["status"], "failed")
            self.assertEqual(digest["item_ids"], [])
            self.assertEqual(digest["ai_generation_failed"], 1)
            self.assertEqual(store.list_brief_items(), [])
            self.assertTrue(store.get_item(row["id"])["summary"])
            self.assertEqual(store.get_item(row["id"])["summary_edit_status"], "failed")
            request.assert_called_once()

    def test_one_failed_article_does_not_discard_or_repeat_other_completed_work(self):
        with fixture.environment("openai") as (store, engine, row, request):
            rows = [dict(row, id=f"partial-{i}", url=f"https://example.org/partial-{i}") for i in range(3)]
            store.put_items(rows)
            def respond(endpoint, body, secret, provider):
                supplied = json.loads(body["input"])
                if supplied["articles"][0]["id"] == "partial-1":
                    raise ai.AIError("模拟第二篇网络失败")
                return fixture.respond(endpoint, body, secret, provider)
            request.side_effect = respond
            outcome = {}
            completed, state = engine._apply_ai(rows, store.get_settings(), lambda _: None, outcome=outcome)
            self.assertEqual([row["id"] for row in completed], ["partial-0", "partial-2"])
            self.assertEqual(outcome["failed_count"], 1)
            self.assertEqual(outcome["edited_ids"], ["partial-0", "partial-2"])
            self.assertEqual(request.call_count, 3)
            self.assertNotIn("ai_summary", store.get_item("partial-1"))
            self.assertIn("1条未完成", state)
            with store._db() as db:
                self.assertEqual(db.execute("SELECT status FROM ai_calls ORDER BY rowid").fetchall(),
                                 [("completed",), ("failed_or_unknown",), ("completed",)])

    def test_missing_key_is_source_only_without_false_completion(self):
        with fixture.environment("openai") as (store, engine, row, request), patch("zhigeng.credentials.get_secret", return_value=""):
            digest = engine.refresh()
            self.assertEqual(digest["generation_mode"], "source_only")
            self.assertIn("来源", digest["ai_status"])
            self.assertEqual(digest["ai_comments_disabled"], 1)
            self.assertNotIn("ai_summary", store.get_item(row["id"]))
            request.assert_not_called()

    def test_incomplete_topic_never_commits_snapshots(self):
        with fixture.environment("openai") as (store, engine, row, request), patch.object(fixture, "APPRAISAL", "只有一个观点且并没有完整的五条评论。"), patch.object(topic_digest, "_commit") as commit:
            digest = engine.generate_topic_digest("小麦与城市", max_items=1)
            self.assertEqual(digest["status"], "failed")
            self.assertEqual(digest["item_ids"], [])
            self.assertEqual(request.call_count, 2)
            commit.assert_not_called()

    def test_store_rejects_incomplete_completed_write_without_destroying_previous(self):
        with fixture.environment("openai") as (store, engine, row, request):
            store.put_items([row]); before = store.get_item(row["id"])
            for body, comments in (("短文", fixture.APPRAISAL), (row["summary"], "")):
                with self.assertRaises(ValueError):
                    store.update_item_ai(row["id"], body, "时事", appraisal=comments, edited=True)
                self.assertEqual(store.get_item(row["id"]), before)

    def test_force_prepares_comments_for_short_original_but_opening_does_not(self):
        with fixture.environment("openai") as (store, engine, row, request):
            store.put_items([row])
            engine.ensure_article_summary(row["id"])
            request.assert_not_called()
            result = engine.ensure_article_summary(row["id"], force=True)
            self.assertTrue(result["summary_edited"])
            self.assertEqual(result["item"]["ai_summary"], row["summary"])
            self.assertTrue(has_complete_appraisal(result["item"]["ai_appraisal"]))
            request.assert_called_once()

    def test_import_returns_explicit_failed_or_ready_and_retains_source(self):
        with fixture.environment("openai") as (store, engine, row, request):
            id_ = engine.import_article("私人谷物笔记", "", fixture.MATERIAL)
            with patch.object(fixture, "APPRAISAL", ""):
                failed = engine.prepare_import_comments(id_)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["item"]["content"], fixture.MATERIAL)
            ready = engine.prepare_import_comments(id_)
            self.assertEqual(ready["status"], "ready")
            self.assertTrue(ready["item"]["saved"])
            self.assertEqual(ready["item"]["ai_summary"], fixture.MATERIAL)
            self.assertTrue(has_complete_appraisal(ready["item"]["ai_appraisal"]))
            self.assertEqual(ready["item"]["ai_impact"], fixture.IMPACT)
            self.assertEqual(request.call_count, 2)
