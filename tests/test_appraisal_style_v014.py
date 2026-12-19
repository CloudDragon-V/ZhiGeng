"""Check the new editorial brief reaches every real generation route.

Transport is a fixture: these tests validate routing, context and persistence,
not the subjective quality of any provider's live prose.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from brief_fixture_v026 import LONG_BRIEF
from zhigeng import ai
from zhigeng.appraisal import has_too_many_appraisals, split_appraisal
from zhigeng.discussion import DiscussionService
from zhigeng.engine import Engine
from zhigeng.sources import build_item
from zhigeng.store import Store, now_iso


SOURCE = {"name": "评议样例来源", "kind": "rss", "url": "https://example.org/feed",
          "category": "兴趣探索", "enabled": True}
MATERIAL = ("苏美尔神话中，谷物用于制作面包和酒。文章讨论小麦与城市、文字之间的联系。"
            "早期文字记录涉及谷物储存和税收，文中也以水稻和玉米对照不同地区的主粮。")
IMPACT = dict(event=0, event_reason="古代粮食管理记录不会改变读者当前的生活安排。",
              reading=2, reading_reason="账本中的实物与数量有助于理解早期文字的用途。")
APPRAISAL = ("1. 谷物的储存和税收进入早期文字记录，口粮也就进了城市的账本。"
             "粮食怎样存、税怎样收，都需要记清楚，日常生计由此与城市管理连在一起。"
             "\n\n2. 沿着这些具体事务读文明史，可以看见制度怎样落到生活中。"
             "神话里的谷物负责酿酒和做面包，账本里的谷物还得把数目对上。"
             "\n\n3. 水稻与玉米的对照把主粮差异摆出来，地域经验由此进入讨论。"
             "\n\n4. 早期记录留下储存和征税的细节，让读者能够沿着具体事务理解文字用途。"
             "\n\n5. 面包和酒在同一叙事中出现，文章把日常饮食与神话表达联系到了一起。")


def respond(endpoint, body, secret, provider):
    supplied = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
    if "candidates" in supplied:
        payload = {"items": [{"id": row["id"], "reason": "材料讨论小麦、文字与城市的关系。"}
                             for row in supplied["candidates"][:supplied["max_items"]]]}
    elif "articles" in supplied:
        payload = {"items": [{"id": row["id"], "appraisal": APPRAISAL, "impact": IMPACT,
                              **({"summary": LONG_BRIEF} if row["summary_mode"] == "ai" else {})}
                             for row in supplied["articles"]]}
    else:
        payload = {"appraisal": APPRAISAL}
    content = json.dumps(payload, ensure_ascii=False)
    if provider == "deepseek":
        return {"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                "usage": {"total_tokens": 100}}
    return {"status": "completed", "output": [{"content": [{"type": "output_text", "text": content}]}],
            "usage": {"total_tokens": 100}}


@contextmanager
def environment(provider):
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory))
        for source in store.list_sources():
            store.delete_source(source["id"])
        store.upsert_source(SOURCE)
        source = store.list_sources()[0]
        item = build_item(source, "文明的历史是小麦的历史", "https://example.org/wheat", MATERIAL * 4, now_iso())
        store.save_settings({"ai_provider": provider, provider + "_model": "custom-text-model",
                             "ai_enabled": True, "profile": "广泛见闻，喜欢有判断、有趣的评论。"})
        with patch("zhigeng.credentials.get_secret", return_value="fixture-not-a-real-key"), \
                patch("zhigeng.ai._request_json", side_effect=respond) as request, \
                patch("zhigeng.engine.fetch_source", return_value=[item]), \
                patch("zhigeng.topic_digest.fetch_source", return_value=[item]), \
                patch("zhigeng.topic_digest.search_topic", return_value=[]), \
                patch("zhigeng.engine.fetch_article_content", side_effect=AssertionError("Unexpected network")), \
                patch("zhigeng.topic_digest.fetch_article_content", side_effect=AssertionError("Unexpected network")), \
                patch("zhigeng.engine.Engine._enrich_commentary", return_value=0):
            yield store, Engine(store), item, request


class AppraisalStyleRoutesTests(unittest.TestCase):
    def assert_editorial_request(self, request, provider, *, regeneration=False):
        editorial = []
        for call in request.call_args_list:
            _, body, _, routed = call.args
            self.assertEqual(routed, provider)
            supplied = json.loads(body["messages"][-1]["content"] if provider == "deepseek" else body["input"])
            if "candidates" in supplied:
                continue
            instructions = body["messages"][0]["content"] if provider == "deepseek" else body["instructions"]
            self.assertEqual(instructions.count(ai.APPRAISAL_STYLE_INSTRUCTIONS), 1)
            self.assertEqual(body["model"], "custom-text-model")
            editorial.append(supplied)
        self.assertEqual(len(editorial), 1)
        if regeneration:
            self.assertNotIn("ai_appraisal", editorial[0]["article"])
            self.assertNotIn("旧评议不应继续影响新稿", json.dumps(editorial, ensure_ascii=False))
            self.assertIn("有趣", editorial[0]["reading_preferences"]["profile"])
            self.assertIn("写5条不同角度", editorial[0]["current_message"])

    def test_ordinary_refresh_routes_style_and_saves_appraisal_for_both_providers(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), environment(provider) as (store, engine, item, request):
                result = engine.refresh()
                self.assertEqual(result["item_ids"], [item["id"]])
                self.assertEqual(store.get_item(item["id"])["ai_appraisal"], APPRAISAL)
                self.assertEqual(len(split_appraisal(store.get_item(item["id"])["ai_appraisal"])), 5)
                self.assert_editorial_request(request, provider)

    def test_topic_uses_same_style_and_keeps_original_appraisal_for_both_providers(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), environment(provider) as (store, engine, item, request):
                store.put_items([dict(item, ai_appraisal="旧评议不应继续影响新稿")])
                before = store.get_item(item["id"])
                result = engine.generate_topic_digest("小麦与城市", max_items=1)
                self.assertEqual(result["status"], "ready")
                self.assertEqual(len(result["item_ids"]), 1)
                self.assertNotEqual(result["item_ids"][0], item["id"])
                self.assertEqual(store.get_item(result["item_ids"][0])["ai_appraisal"], APPRAISAL)
                self.assertEqual(store.get_item(item["id"]), before)
                self.assert_editorial_request(request, provider)

    def test_regeneration_uses_same_style_without_old_prose_or_setting_changes(self):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), environment(provider) as (store, engine, item, request):
                item["ai_appraisal"] = "旧评议不应继续影响新稿"
                store.put_items([item])
                settings = store.get_settings()
                result = DiscussionService(store).appraise(item)
                self.assertEqual(result, APPRAISAL)
                self.assertEqual(store.get_settings(), settings)
                self.assertEqual(store.get_item(item["id"])["ai_appraisal"], item["ai_appraisal"])
                self.assert_editorial_request(request, provider, regeneration=True)

    def test_shared_brief_keeps_function_mechanism_personality_and_grounding(self):
        # Editorial requirements stay explicit even if a future refactor rewrites
        # or splits the shared prompt. This is not a generated-style evaluator.
        instructions = ai.APPRAISAL_STYLE_INSTRUCTIONS
        for requirement in ("每篇写5条", "不同的实质内容", "不超过1200字", "具体用途", "联系的中间环节",
                            "轻巧的幽默", "惊讶、欣赏、不满或惋惜", "黑色幽默或地狱笑话",
                            "不做仇恨攻击或赞美暴力", "情绪来自材料", "不把每条内容强拉到求职",
                            "不强行补齐", "不补造事实", "并不意味着", "不是……而是……"):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, instructions)

    def test_six_numbered_generated_opinions_rejected_by_curation_and_regeneration(self):
        too_many = "\n\n".join(f"{index}. 独立评议{index}。" for index in range(1, 7))
        row = {"id": "one", "summary": LONG_BRIEF, "appraisal": too_many, "category": "兴趣探索", "attention": "兴趣探索", "quality": "正常"}
        with self.assertRaises(ai.AIError):
            ai.validate_result({"items": [row]}, [{"id": "one"}])
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider), environment(provider) as (store, engine, item, request):
                with patch(__name__ + ".APPRAISAL", too_many):
                    with self.assertRaisesRegex(ai.AIError, "最多5条"):
                        DiscussionService(store).appraise(item)
                with store._db() as db:
                    self.assertEqual(db.execute("SELECT status FROM ai_calls").fetchall(), [("failed_or_unknown",)])


class AppraisalSplitTests(unittest.TestCase):
    def test_old_unnumbered_paragraphs_remain_one_complete_opinion(self):
        value = "这是第一段。\n\n这是同一评议的另一段。"
        self.assertEqual(split_appraisal(value), [value])
        self.assertFalse(has_too_many_appraisals(value))

    def test_numbered_sections_keep_their_internal_paragraphs(self):
        value = "1. 第一条。\n\n同条的补充解释。\n\n2. 第二条。"
        self.assertEqual(split_appraisal(value), ["第一条。\n\n同条的补充解释。", "第二条。"])

    def test_one_to_five_and_common_numbering_punctuation(self):
        for count in range(1, 6):
            for separator in (". ", "． ", "、", ") ", "）"):
                with self.subTest(count=count, separator=separator):
                    parts = [f"评议{index}。" for index in range(1, count + 1)]
                    value = "\n\n".join(f"{index}{separator}{part}" for index, part in enumerate(parts, 1))
                    self.assertEqual(split_appraisal(value), parts)
                    self.assertFalse(has_too_many_appraisals(value))

    def test_irregular_or_decimal_numbering_never_drops_text(self):
        for value in ("序言\n1. 一。\n2. 二。", "1. 一。\n3. 三。", "1. 一。\n1. 另一条。",
                      "1.5亿元用于建设。\n\n2.8亿元用于运维。"):
            with self.subTest(value=value):
                self.assertEqual(split_appraisal(value), [value])

    def test_over_limit_legacy_text_is_kept_whole(self):
        value = "\n\n".join(f"{index}. 旧评议{index}。" for index in range(1, 7))
        self.assertEqual(split_appraisal(value), [value])
        self.assertTrue(has_too_many_appraisals(value))

    def test_empty_appraisal_has_no_sections(self):
        for value in (None, "", " \n\t"):
            self.assertEqual(split_appraisal(value), [])


if __name__ == "__main__":
    unittest.main()
