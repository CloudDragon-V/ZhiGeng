from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
import json
import io
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from zhigeng.store import Store, DEFAULT_SETTINGS, SHANGHAI, now_iso
from zhigeng.sources import parse_rss, SourceError, build_item, plain_text, canonical_url
from zhigeng.engine import AUTO_SOURCE_LIMIT, Engine, select_items, eligible, classify_local
from zhigeng.reading_policy import source_length
from zhigeng.ai import validate_result, parse_response, AIError
from zhigeng import ai
from brief_fixture_v026 import LONG_BRIEF
from test_digest_generation_v026 import DIGEST
from test_appraisal_style_v014 import APPRAISAL, IMPACT

SOURCE = {"id": 1, "name": "测试来源", "url": "https://example.org/feed", "kind": "rss", "category": "时事", "enabled": True}


def make_item(n=1, source=SOURCE):
    return build_item(source, f"测试新闻{n}：关于领域{n}的独立报道", f"https://example.org/news/{n}", "馆方公布了开馆日期和展区安排，学生可以预约参观。展品包括不同时期的实物和历史档案，参观者可以参加讲解活动并查阅对应的介绍材料。" * 3, now_iso(), "作者甲")


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        secret_mock = patch("zhigeng.credentials.get_secret", return_value="")
        secret_mock.start()
        self.addCleanup(secret_mock.stop)
    def tearDown(self):
        self.tmp.cleanup()  # Fails on Windows if SQLite handles leak.

    def test_defaults_and_settings_validation(self):
        self.assertEqual(self.store.get_settings()["morning_time"], "08:00")
        self.assertEqual(self.store.get_settings()["evening_time"], "20:00")
        for bad in ({"morning_time": "25:00"}, {"evening_time": "07:00"}, {"max_items": 0}, {"api_key": "secret"}, {"blocked_terms": "word"}):
            with self.assertRaises(ValueError): self.store.save_settings(bad)

    def test_flags_survive_refetch_but_stale_ai_does_not(self):
        item = make_item()
        item["summary"] *= 6
        self.assertGreater(source_length(item), 1000)
        self.store.put_items([item])
        self.store.set_item_flags(item["id"], read=True, saved=True, feedback="useful")
        self.store.update_item_ai(item["id"], "AI摘要", "时事")
        self.store.put_items([item])
        self.assertEqual(self.store.get_item(item["id"])["ai_summary"], "AI摘要")
        self.store.put_items([dict(item, summary="来源已修改")])
        result = self.store.get_item(item["id"])
        self.assertTrue(result["saved"]); self.assertTrue(result["read"])
        self.assertEqual(result["feedback"], "useful")
        self.assertNotIn("ai_summary", result)

    def test_api_ledger_is_atomic_and_persistent_without_daily_limit(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            calls = list(pool.map(lambda _: self.store.reserve_ai_call(4), range(12)))
        self.assertEqual(len(set(calls)), 12)
        again = Store(Path(self.tmp.name))
        self.assertIsNotNone(again.reserve_ai_call(0))
        self.assertEqual(again.stats()["ai_calls_today"], 13)

    def test_slot_claim_and_completion(self):
        self.assertTrue(self.store.acquire_slot("2026-11-27:morning"))
        self.assertFalse(self.store.acquire_slot("2026-11-27:morning"))
        self.store.release_slot("2026-11-27:morning")
        self.assertTrue(self.store.acquire_slot("2026-11-27:morning"))

    def test_manual_import_is_saved(self):
        id_ = Engine(self.store).import_article("手动文章", "https://example.org/manual", "用户选中的正文")
        self.assertEqual(self.store.list_items(saved_only=True)[0]["id"], id_)
        with self.assertRaises(ValueError): Engine(self.store).import_article("坏链接", "file:///C:/secret", "正文")

    def test_manual_import_without_link_keeps_text_without_fabricated_url(self):
        content = "保留用户主动导入的文本。" * 300
        engine = Engine(self.store)
        first = engine.import_article("无链接摘录", "", content)
        self.assertEqual(first, engine.import_article("无链接摘录", "", content))
        item = self.store.get_item(first)
        self.assertEqual(item["url"], "")
        self.assertEqual(item["content"], content)
        self.assertTrue(item["saved"])

    def test_sources_crud(self):
        count = len(self.store.list_sources())
        id_ = self.store.upsert_source({"name": "自选", "kind": "rss", "url": "https://example.org/feed", "category": "兴趣探索"})
        self.assertEqual(len(self.store.list_sources()), count + 1)
        self.store.delete_source(id_)
        self.assertEqual(len(self.store.list_sources()), count)

    def test_old_saved_items_and_digest_survive_more_than_5000_newer_items(self):
        older = [dict(make_item(n), fetched_at="2026-01-01T08:00:00+08:00") for n in range(3)]
        newer = [dict(make_item(n), fetched_at="2026-11-27T08:00:00+08:00") for n in range(3, 5010)]
        self.store.put_items(older + newer)
        self.store.set_item_flags(older[0]["id"], saved=True)
        self.store.set_item_flags(older[2]["id"], saved=True)
        self.store.save_digest({"id": "old-digest", "created_at": "2026-01-01T09:00:00+08:00", "slot_key": "", "item_ids": [older[2]["id"], older[1]["id"], older[0]["id"]], "status": "ready"})
        self.assertEqual({x["id"] for x in self.store.list_items(saved_only=True)}, {older[0]["id"], older[2]["id"]})
        self.assertEqual([x["id"] for x in self.store.list_items(digest_id="old-digest")], [older[2]["id"], older[1]["id"], older[0]["id"]])
        self.assertEqual([x["id"] for x in self.store.list_items(digest_id="old-digest", saved_only=True, limit=1)], [older[2]["id"]])
        self.assertEqual(self.store.stats()["saved"], 2)
        self.assertEqual(self.store.stats()["total"], 5010)

    def test_digest_filters_before_limit_and_skips_missing_or_hidden_items(self):
        items = [make_item(n) for n in range(3)]
        items[0]["category"] = "兴趣探索"
        self.store.put_items(items)
        self.store.set_item_flags(items[1]["id"], dismissed=True)
        self.store.save_digest({"id": "filtered", "created_at": now_iso(), "slot_key": "", "item_ids": ["missing", *[x["id"] for x in items]], "status": "ready"})
        self.assertEqual([x["id"] for x in self.store.list_items(digest_id="filtered", category="时事", limit=1)], [items[2]["id"]])
        self.assertEqual(self.store.list_items(digest_id="missing"), [])
        self.assertEqual(self.store.list_items(digest_id="filtered", limit=0), [])

    def test_deleted_item_stays_in_saved_collection(self):
        item = make_item()
        self.store.put_items([item])
        self.store.set_item_flags(item["id"], saved=True, dismissed=True)
        self.assertEqual(self.store.list_items(), [])
        self.assertEqual([x["id"] for x in self.store.list_items(saved_only=True)], [item["id"]])

    def test_hide_digest_keeps_slot_history_and_can_restore(self):
        digest = {"id": "hide-me", "created_at": now_iso(), "slot_key": "2026-11-27:morning", "status": "ready", "item_ids": []}
        self.store.save_digest(digest)
        self.store.set_digest_deleted(digest["id"])
        self.assertEqual(self.store.list_digests(), [])
        self.assertTrue(self.store.list_digests(include_deleted=True)[0]["deleted"])
        self.assertIn(digest["slot_key"], self.store.completed_slots())
        self.assertTrue(self.store.get_digest(digest["id"])["deleted"])
        self.store.set_digest_deleted(digest["id"], False)
        self.assertEqual(len(self.store.list_digests()), 1)


class FeedTests(unittest.TestCase):
    def test_rss_entities_html_and_tracking_identity(self):
        data = b'<rss><channel><item><title>A &amp; B</title><link>https://example.org/1?utm_source=x</link><description>&lt;p&gt;hello&lt;/p&gt;&lt;script&gt;bad()&lt;/script&gt;</description><pubDate>Fri, 27 Nov 2026 08:00:00 GMT</pubDate></item></channel></rss>'
        item = parse_rss(data, SOURCE)[0]
        self.assertEqual(item["title"], "A & B")
        self.assertEqual(item["summary"], "hello")
        self.assertIn("utm_source", item["url"])  # preserve source attribution
        self.assertEqual(item["id"], build_item(SOURCE, "A", "https://example.org/1", "B")["id"])
        self.assertIn("+08:00", item["published_at"])

    def test_atom_and_invalid_link(self):
        data = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom</title><link href="https://example.org/a"/><summary>Details</summary><updated>2026-11-27T00:00:00Z</updated></entry><entry><title>Danger</title><link href="javascript:alert(1)"/></entry></feed>'
        self.assertEqual(len(parse_rss(data, SOURCE)), 1)

    def test_rejects_login_page_and_entity_declarations(self):
        for data in (b'<html><body>Login</body></html>', b'<!DOCTYPE rss [<!ENTITY x "boom">]><rss/>', b'not XML'):
            with self.assertRaises(SourceError): parse_rss(data, SOURCE)

    def test_source_has_no_date_does_not_invent_one(self):
        item = parse_rss(b'<rss><channel><item><title>No date</title><link>https://example.org/a</link></item></channel></rss>', SOURCE)[0]
        self.assertEqual(item["published_at"], "")

    def test_placeholder_excerpt_is_title_only(self):
        for summary in ("点击查看原文&gt;", "<p>阅读原文 →</p>", "Read more...", ""):
            item = build_item(SOURCE, "来源标题", "https://example.org/t", summary)
            self.assertEqual(item["summary"], "")
            self.assertEqual(item["content_scope"], "title_only")
            self.assertEqual(item["evidence_label"], "仅标题，未读取正文")
            self.assertEqual(item["source_category"], "时事")


class RankingTests(unittest.TestCase):
    def test_blocks_terms_and_authors(self):
        item = make_item()
        settings = deepcopy(DEFAULT_SETTINGS)
        settings["blocked_terms"] = ["独立报道"]
        self.assertFalse(eligible(item, settings))
        settings["blocked_terms"] = []; settings["blocked_authors"] = ["作者甲"]
        self.assertFalse(eligible(item, settings))

    def test_excludes_sent_negative_and_old_news(self):
        items = [make_item(n) for n in range(1, 5)]
        items[1]["feedback"] = "unreliable"
        items[2]["published_at"] = (datetime.now(SHANGHAI) - timedelta(days=20)).isoformat()
        result = select_items(items, DEFAULT_SETTINGS, items, {items[0]["id"]})
        self.assertEqual([x["id"] for x in result], [items[3]["id"]])

    def test_near_duplicate_titles_are_collapsed(self):
        a = make_item(); b = make_item(2)
        b["title"] = a["title"] + "（更新）"
        self.assertEqual(len(select_items([a, b], DEFAULT_SETTINGS, [])), 1)

    def test_future_publication_and_reclassified_old_news_are_excluded(self):
        now = datetime(2026, 11, 27, 22, 10, tzinfo=SHANGHAI)
        future = make_item(1)
        future["published_at"] = (now + timedelta(hours=2)).isoformat()
        old = make_item(2)
        old["title"] = "2020年的大模型发布新闻"
        old["published_at"] = datetime(2020, 11, 27, tzinfo=SHANGHAI).isoformat()
        old["category"], old["reason"] = classify_local(old)
        self.assertEqual(old["category"], "个人发展")
        self.assertEqual(select_items([future, old], DEFAULT_SETTINGS, [], now=now), [])
        tolerated = dict(future, published_at=(now + timedelta(minutes=10)).isoformat())
        self.assertEqual(len(select_items([tolerated], DEFAULT_SETTINGS, [], now=now)), 1)


class EngineTests(unittest.TestCase):
    def setUp(self):
        PersistenceTests.setUp(self)
        commentary_mock = patch("zhigeng.engine.Engine._enrich_commentary", return_value=0)
        commentary_mock.start()
        self.addCleanup(commentary_mock.stop)
        self.enterContext(patch("zhigeng.engine.fetch_article_content", side_effect=OSError("offline")))
    tearDown = PersistenceTests.tearDown

    def test_source_failure_is_visible_and_failed_slot_not_completed(self):
        with patch("zhigeng.engine.fetch_source", side_effect=SourceError("网络不可用")):
            digest = Engine(self.store).refresh("2026-11-27:morning")
        self.assertEqual(digest["status"], "failed")
        self.assertEqual(len(digest["errors"]), AUTO_SOURCE_LIMIT)
        self.assertNotIn("2026-11-27:morning", self.store.completed_slots())
        self.assertIn("2026-11-27:morning", self.store.attempted_slots())
        self.assertEqual(sum("失败" in x["status"] for x in self.store.list_sources()), AUTO_SOURCE_LIMIT)

    def test_successful_slot_deduplicated_across_engine_restart(self):
        with patch("zhigeng.engine.fetch_source", side_effect=lambda source: [make_item(source["id"], source)]) as fetch:
            digest = Engine(self.store).refresh("2026-11-27:evening")
            again = Engine(self.store).refresh("2026-11-27:evening")
        self.assertEqual(fetch.call_count, AUTO_SOURCE_LIMIT)
        self.assertEqual(digest["id"], again["id"])
        self.assertTrue(again["already_completed"])

    def test_partial_source_success_and_finite_batch(self):
        def fetch(source):
            if source["id"] == 1: raise SourceError("超时")
            return [make_item(source["id"] * 100 + n, source) for n in range(20)]
        with patch("zhigeng.engine.fetch_source", side_effect=fetch):
            result = Engine(self.store).refresh()
        self.assertEqual(result["status"], "partial")
        self.assertLessEqual(len(result["item_ids"]), self.store.get_settings()["max_items"])
        self.assertEqual(len(result["errors"]), 1)

    def test_title_only_batch_never_calls_ai_or_spends_budget(self):
        item = build_item(SOURCE, "只有标题", "https://example.org/title", "点击查看原文>")
        with patch("zhigeng.ai.curate") as curate:
            selected, status = Engine(self.store)._apply_ai([item], self.store.get_settings(), lambda _: None)
        self.assertEqual(selected, [])
        self.assertIn("没有可用于整理的正文", status)
        curate.assert_not_called()
        self.assertEqual(self.store.stats()["ai_calls_today"], 0)

    def test_hidden_digest_does_not_regenerate_or_resend_its_articles(self):
        item = make_item()
        with patch("zhigeng.engine.fetch_source", return_value=[item]) as fetch:
            engine = Engine(self.store)
            original = engine.refresh("2026-11-27:morning")
            self.store.set_digest_deleted(original["id"])
            count = fetch.call_count
            same_slot = engine.refresh("2026-11-27:morning")
            self.assertEqual(same_slot["id"], original["id"])
            self.assertEqual(fetch.call_count, count)
            next_slot = engine.refresh("2026-11-27:evening")
            self.assertEqual(next_slot["item_ids"], [])


class AIContractTests(unittest.TestCase):
    def setUp(self):
        self.item = make_item()
        self.row = {"id": self.item["id"], "appraisal": APPRAISAL, "impact": IMPACT}

    def test_unknown_duplicate_missing_ids_rejected(self):
        for rows in ([dict(self.row, id="fabricated")], [self.row, self.row], []):
            with self.assertRaises(AIError): validate_result({"items": rows}, [self.item])

    def test_output_cannot_inject_url_or_verified_label(self):
        with self.assertRaises(AIError): validate_result({"items": [dict(self.row, url="https://evil.example")]}, [self.item])
        with self.assertRaises(AIError): validate_result({"items": [dict(self.row, verification="已核实为真")]}, [self.item])
        for quality in ("已核实为真", "情绪表达较多", "事实待核实"):
            result, = validate_result({"items": [dict(self.row, quality=quality, category="伪造分类")]}, [self.item])
            self.assertEqual(result["summary"], self.item["summary"])
            self.assertEqual(result["category"], self.item["category"])
            self.assertNotIn("quality", result)
            self.assertNotIn("attention", result)

    def test_refusal_truncation_and_invalid_json(self):
        for response in ({"status": "incomplete"}, {"status": "completed", "output": [{"content": [{"type": "refusal"}]}]}, {"status": "completed", "output": [{"content": [{"type": "output_text", "text": "broken"}]}]}):
            with self.assertRaises(AIError): parse_response(response, [self.item])



class ProviderTests(unittest.TestCase):
    setUp = PersistenceTests.setUp
    tearDown = PersistenceTests.tearDown

    def _row(self, item):
        return {"id": item["id"], "summary": DIGEST, "appraisal": APPRAISAL, "impact": IMPACT}

    def _deepseek(self, item, content=None, finish="stop", **extra):
        return {"choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": json.dumps({"items": [self._row(item)]}, ensure_ascii=False) if content is None else content}}], **extra}

    def _response(self, payload):
        return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def test_legacy_sqlite_adds_provider_defaults_without_losing_user_data(self):
        item = make_item()
        self.store.put_items([item]); self.store.set_item_flags(item["id"], read=True, saved=True)
        old_settings = self.store.get_settings()
        old_settings.pop("ai_provider"); old_settings.pop("deepseek_model")
        old_settings.update(openai_model="ft:gpt-custom:owner:name", morning_time="06:40", evening_time="19:40")
        self.store.save_digest({"id": "legacy", "created_at": now_iso(), "slot_key": "2026-11-27:morning", "status": "ready", "item_ids": [item["id"]]})
        with self.store._db() as db:
            db.execute("UPDATE settings SET data=? WHERE id=1", (json.dumps(old_settings),))
        reopened = Store(Path(self.tmp.name))
        settings = reopened.get_settings()
        self.assertEqual(settings["ai_provider"], "openai")
        self.assertEqual(settings["deepseek_model"], "deepseek-flash")
        self.assertEqual(settings["openai_model"], "ft:gpt-custom:owner:name")
        self.assertEqual(settings["morning_time"], "06:40")
        self.assertTrue(reopened.get_item(item["id"])["read"])
        self.assertTrue(reopened.get_item(item["id"])["saved"])
        self.assertIn("2026-11-27:morning", reopened.completed_slots())
        reopened.save_settings({"ai_provider": "deepseek", "deepseek_model": "deepseek-v4-pro"})
        self.assertEqual(reopened.get_settings()["openai_model"], "ft:gpt-custom:owner:name")

    def test_provider_and_model_validation_allow_freeform_ids(self):
        self.store.save_settings({"ai_provider": "deepseek", "deepseek_model": "my-new.model:v1/custom", "openai_model": "ft:gpt-6.2-sol:org:model"})
        for bad in ({"ai_provider": "unknown"}, {"deepseek_model": ""}, {"openai_model": "model\nInjected"}):
            with self.assertRaises(ValueError): self.store.save_settings(bad)

    def test_deepseek_request_has_own_endpoint_key_json_mode_and_schema_example(self):
        item = dict(make_item(), article_content=LONG_BRIEF)
        with patch("zhigeng.ai.urlopen", return_value=self._response(self._deepseek(item))) as network:
            rows, usage = ai.curate([item], "个人档案", "deepseek-flash", "test-deepseek-key", provider="deepseek")
        request = network.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-deepseek-key")
        body = json.loads(request.data)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertIn("json", body["messages"][0]["content"].lower())
        self.assertIn('"items"', body["messages"][0]["content"])
        self.assertIn('"summary"', body["messages"][0]["content"])
        self.assertIn('"appraisal"', body["messages"][0]["content"])
        for field in ("quality", "attention"):
            self.assertNotIn(field, body["messages"][0]["content"])
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertNotIn("instructions", body)
        self.assertNotIn("tools", body)
        self.assertEqual(rows[0]["id"], item["id"])
        self.assertIsNone(usage)
        network.assert_called_once()

    def test_openai_stays_on_responses_with_selected_model_and_key(self):
        item = dict(make_item(), article_content=LONG_BRIEF)
        payload = {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps({"items": [self._row(item)]})}]}]}
        with patch("zhigeng.ai.urlopen", return_value=self._response(payload)) as network:
            ai.curate([item], "档案", "gpt-custom", "test-openai-key", provider="openai")
        request = network.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-openai-key")
        body = json.loads(request.data)
        self.assertEqual(body["model"], "gpt-custom")
        self.assertEqual(body["text"]["format"]["type"], "json_schema")
        fields = body["text"]["format"]["schema"]["properties"]["items"]["items"]
        self.assertEqual(set(fields["required"]), {"id", "summary", "appraisal", "impact"})
        self.assertEqual(set(fields["properties"]), set(fields["required"]))
        self.assertFalse(fields["additionalProperties"])
        self.assertNotIn("messages", body)

    def test_deepseek_blank_truncation_refusal_and_malformed_results_rejected(self):
        item = make_item()
        invalid = [self._deepseek(item, "   "), self._deepseek(item, finish="length"), self._deepseek(item, finish="content_filter"), self._deepseek(item, "not json"), {"choices": []}, {"error": {"message": "bad"}}, self._deepseek(item, json.dumps({"items": [dict(self._row(item), id="fabricated")]}))]
        refusal = self._deepseek(item); refusal["choices"][0]["message"]["refusal"] = "refused"
        invalid.append(refusal)
        for response in invalid:
            with self.subTest(response=response):
                with self.assertRaises(AIError): ai.parse_deepseek_response(response, [item])

    def test_paid_http_failure_does_not_retry_or_switch_provider(self):
        error = HTTPError("https://api.deepseek.com/chat/completions", 429, "limited", {}, None)
        with patch("zhigeng.ai.urlopen", side_effect=error) as network:
            with self.assertRaisesRegex(AIError, "DeepSeek HTTP 429"):
                ai.curate([dict(make_item(), article_content=LONG_BRIEF)], "档案", "deepseek-flash", "test-only-key", provider="deepseek")
        network.assert_called_once()
        self.assertEqual(network.call_args.args[0].full_url, "https://api.deepseek.com/chat/completions")

    def test_models_directory_is_get_valid_unique_ids_only(self):
        payload = {"data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-flash"}, {"id": "deepseek-flash"}, {"id": ""}, {"id": 123}, {"id": "bad\nheader"}, None, {"id": "space model"}]}
        with patch("zhigeng.ai.urlopen", return_value=self._response(payload)) as network:
            result = ai.list_models("deepseek", "test-deepseek-key")
        self.assertEqual(result, ["deepseek-flash", "deepseek-v4-pro"])
        request = network.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.deepseek.com/models")
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        with patch("zhigeng.ai.urlopen", return_value=self._response({"data": [{"id": "gpt-example"}]})) as network:
            self.assertEqual(ai.list_models("openai", "test-openai-key"), ["gpt-example"])
        self.assertEqual(network.call_args.args[0].full_url, "https://api.openai.com/v1/models")

    def test_models_engine_uses_provider_snapshot_and_no_generation_budget(self):
        self.store.save_settings({"ai_provider": "openai"})
        with patch("zhigeng.credentials.get_secret", return_value="test-deepseek-key") as secret, patch("zhigeng.ai.list_models", return_value=["deepseek-flash"]) as models:
            self.assertEqual(Engine(self.store).list_models("deepseek"), ["deepseek-flash"])
        secret.assert_called_once_with("deepseek")
        models.assert_called_once_with("deepseek", "test-deepseek-key")
        self.assertEqual(self.store.stats()["ai_calls_today"], 0)
        self.assertEqual(self.store.get_settings()["ai_provider"], "openai")

    def test_engine_routes_generation_and_test_to_selected_provider(self):
        self.store.save_settings({"ai_provider": "deepseek", "deepseek_model": "custom-deepseek", "ai_enabled": True})
        engine = Engine(self.store); item = dict(make_item(), article_content=LONG_BRIEF); self.store.put_items([item])
        with patch("zhigeng.credentials.get_secret", return_value="test-deepseek-key") as secret, patch("zhigeng.ai.curate", return_value=([self._row(item)], None)) as curate:
            result, status = engine._apply_ai([item], self.store.get_settings(), lambda _: None)
        secret.assert_called_once_with("deepseek")
        self.assertEqual(curate.call_args.args[2:4], ("custom-deepseek", "test-deepseek-key"))
        self.assertEqual(curate.call_args.kwargs, {"provider": "deepseek"})
        self.assertIn("DeepSeek", status)
        self.assertEqual(result[0]["ai_summary"], DIGEST)
        self.assertEqual(result[0]["ai_impact"], IMPACT)
        self.assertTrue(result[0]["ai_appraisal"])
        self.assertNotIn("ai_quality", result[0])
        self.assertEqual(self.store.stats()["ai_calls_today"], 1)
        with patch("zhigeng.credentials.get_secret", return_value="test-deepseek-key") as secret, patch("zhigeng.ai.curate", return_value=([], None)) as curate:
            self.assertIn("DeepSeek", engine.test_ai())
        secret.assert_called_once_with("deepseek")
        self.assertEqual(curate.call_args.kwargs, {"provider": "deepseek"})
        self.assertEqual(self.store.stats()["ai_calls_today"], 2)

    def test_removed_verification_has_no_key_or_network_path_and_keeps_history(self):
        item = make_item()
        historical = {"verdict": "待核实", "explanation": "旧版已保存的记录", "citations": [], "checked_at": "2026-11-27T08:00:00+08:00"}
        self.store.put_items([dict(item, verification=historical)])
        self.store.set_item_flags(item["id"], saved=True, read=True)
        with patch("zhigeng.credentials.get_secret") as secret, patch("zhigeng.ai.urlopen") as network:
            for provider in ("openai", "deepseek"):
                self.store.save_settings({"ai_provider": provider})
                self.assertFalse(hasattr(Engine(self.store), "verify_item"))
            self.assertFalse(hasattr(ai, "verify"))
            self.assertFalse(hasattr(ai, "parse_verification"))
            self.assertFalse(hasattr(ai, "VERIFY_SCHEMA"))
        secret.assert_not_called()
        network.assert_not_called()
        restored = Store(Path(self.tmp.name)).get_item(item["id"])
        self.assertEqual(restored["verification"], historical)
        self.assertTrue(restored["saved"])
        self.assertTrue(restored["read"])
        self.assertEqual(self.store.stats()["ai_calls_today"], 0)

    def test_missing_selected_key_does_not_fall_back_to_other_provider(self):
        self.store.save_settings({"ai_provider": "deepseek", "ai_enabled": True})
        with patch("zhigeng.credentials.get_secret", side_effect=lambda name: "openai-key-present" if name == "openai" else "") as secret, patch("zhigeng.ai.curate") as curate:
            item = dict(make_item(), article_content=LONG_BRIEF)
            self.store.put_items([item])
            selected, status = Engine(self.store)._apply_ai([item], self.store.get_settings(), lambda _: None)
            self.assertEqual(selected, [item])
        secret.assert_called_once_with("deepseek"); curate.assert_not_called()
        self.assertIn("未配置 DeepSeek", status)
        self.assertEqual(self.store.stats()["ai_calls_today"], 0)


if __name__ == "__main__":
    unittest.main()
