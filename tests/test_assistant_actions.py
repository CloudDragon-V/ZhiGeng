"""Real SQLite transactions for assistant operations, conflicts and undo."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from zhigeng.assistant_actions import AssistantActionExecutor
from zhigeng.store import Store


class AssistantActionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(Path(self.folder.name))
        self.store.put_items([{"id": "article-a", "title": "机器人测试报道", "summary": "测试正文摘要",
                               "fetched_at": "2026-11-28T08:00:00+08:00", "category": "个人发展"},
                              {"id": "article-b", "title": "第二篇报道", "summary": "另一段摘要",
                               "fetched_at": "2026-11-28T08:00:00+08:00", "category": "时事"}])
        self.executor = AssistantActionExecutor(self.store)
        self.source_id = str(self.store.list_sources()[0]["id"])

    def context(self):
        return {"settings": self.store.get_settings(), "sources": self.store.list_sources(),
                "items": self.store.all_items(), "selected_article": None}

    def action(self, type_, changes, target=None):
        result = {"type": type_, "changes": changes}
        if target is not None:
            result["target_id"] = target
        return result

    def snapshot(self):
        with self.store._db() as db:
            return {table: db.execute("SELECT * FROM " + table + " ORDER BY rowid").fetchall()
                    for table in ("settings", "sources", "items", "digests", "ai_calls")}

    def test_mixed_batch_persists_and_undo_restores_all_owned_values(self):
        before = self.context()
        actions = [self.action("update_preferences", {"profile": "多看机器人应用", "blocked_terms": ["标题党"]}),
                   self.action("update_schedule", {"morning_time": "09:00", "evening_time": "21:00", "max_items": 12}),
                   self.action("set_source_enabled", {"enabled": False}, self.source_id),
                   self.action("set_item_state", {"saved": True, "read": True, "feedback": "useful"}, "article-a"),
                   self.action("set_item_state", {"dismissed": True}, "article-b")]
        result = self.executor.apply(actions, before)
        self.assertIsNotNone(result["undo"])
        self.assertIn("晚报时间：20:00 → 21:00", result["messages"])
        self.assertTrue(any("机器人测试报道" in row and "已收藏" in row for row in result["messages"]))
        self.assertTrue(any("已从简报移除" in row for row in result["messages"]))
        reopened = Store(Path(self.folder.name))
        self.assertEqual(reopened.get_settings()["profile"], "多看机器人应用")
        self.assertEqual(reopened.get_settings()["evening_time"], "21:00")
        self.assertTrue(reopened.get_item("article-a")["saved"])
        self.assertTrue(reopened.get_item("article-b")["dismissed"])
        self.assertFalse(reopened.list_sources()[0]["enabled"])
        undone = AssistantActionExecutor(reopened).undo(json.loads(json.dumps(result["undo"])))
        self.assertIsNone(undone["undo"])
        self.assertEqual(self.context(), before)

    def test_multiple_actions_for_same_entity_compare_original_snapshot(self):
        before = self.context()
        result = self.executor.apply([
            self.action("update_schedule", {"morning_time": "21:00"}),
            self.action("update_schedule", {"evening_time": "22:00"}),
            self.action("set_item_state", {"saved": True}, "article-a"),
            self.action("set_item_state", {"read": True}, "article-a"),
        ], before)
        self.assertEqual(len(result["undo"]["entities"]), 2)
        self.assertEqual(self.store.get_settings()["morning_time"], "21:00")
        self.assertTrue(self.store.get_item("article-a")["read"])
        self.executor.undo(result["undo"])
        self.assertEqual(self.context(), before)

    def test_untargeted_manual_changes_survive_apply_and_undo(self):
        context = self.context()
        self.store.save_settings({"openai_model": "custom-model", "max_items": 15})
        self.store.set_item_flags("article-a", read=True)
        self.store.update_source_status(int(self.source_id), "刚刚获取成功")
        result = self.executor.apply([
            self.action("update_preferences", {"profile": "减少无关娱乐"}),
            self.action("set_item_state", {"saved": True}, "article-a"),
            self.action("set_source_enabled", {"enabled": False}, self.source_id),
        ], context)
        self.store.set_item_flags("article-a", feedback="less")
        self.store.save_settings({"deepseek_model": "other-model"})
        self.executor.undo(result["undo"])
        current = self.store.get_settings()
        self.assertEqual(current["openai_model"], "custom-model")
        self.assertEqual(current["deepseek_model"], "other-model")
        self.assertEqual(current["max_items"], 15)
        article = self.store.get_item("article-a")
        self.assertTrue(article["read"])
        self.assertEqual(article["feedback"], "less")
        self.assertFalse(article["saved"])
        self.assertEqual(self.store.list_sources()[0]["status"], "刚刚获取成功")

    def test_conflicting_last_entity_prevents_whole_batch(self):
        context = self.context()
        self.store.set_item_flags("article-b", read=True)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "别处修改"):
            self.executor.apply([
                self.action("update_preferences", {"profile": "不应写入"}),
                self.action("set_item_state", {"read": False}, "article-b"),
            ], context)
        self.assertEqual(self.snapshot(), before)

    def test_unknown_or_removed_target_prevents_other_writes(self):
        context = self.context()
        self.store.delete_source(int(self.source_id))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "移除"):
            self.executor.apply([self.action("update_schedule", {"evening_time": "21:00"}),
                                 self.action("set_source_enabled", {"enabled": False}, self.source_id)], context)
        self.assertEqual(self.snapshot(), before)
        with self.assertRaisesRegex(ValueError, "不在本次对话"):
            self.executor.apply([self.action("set_item_state", {"saved": True}, "article-not-seen")], context)

    def test_selected_article_is_an_allowed_context_target(self):
        context = self.context()
        context["items"] = []
        context["selected_article"] = self.store.get_item("article-a")
        self.executor.apply([self.action("set_item_state", {"saved": True}, "article-a")], context)
        self.assertTrue(self.store.get_item("article-a")["saved"])

    def test_divergent_duplicate_context_fails_without_writing(self):
        context = self.context()
        context["selected_article"] = dict(self.store.get_item("article-a"), saved=True)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "状态不一致"):
            self.executor.apply([self.action("set_item_state", {"saved": True}, "article-a")], context)
        self.assertEqual(self.snapshot(), before)

    def test_unknown_actions_fields_and_provider_edits_are_rejected_atomically(self):
        invalid = [self.action("run_shell", {"command": "nothing"}),
                   self.action("update_preferences", {"openai_model": "forbidden"}),
                   self.action("update_schedule", {"autostart": False}),
                   self.action("set_source_enabled", {"url": "https://example.com"}, self.source_id),
                   self.action("set_item_state", {"title": "wrong"}, "article-a"),
                   dict(self.action("update_schedule", {"max_items": 9}), extra="not-allowed"),
                   self.action("update_schedule", {"max_items": 9}, "2")]
        before = self.snapshot()
        for action in invalid:
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.executor.apply([self.action("set_item_state", {"saved": True}, "article-a"), action], self.context())
            self.assertEqual(self.snapshot(), before)

    def test_type_and_bounds_validation_preserves_database(self):
        invalid = [self.action("update_schedule", {"max_items": True}),
                   self.action("update_schedule", {"max_items": 2}),
                   self.action("update_schedule", {"max_items": 21}),
                   self.action("update_schedule", {"morning_time": "25:00"}),
                   self.action("update_schedule", {"schedule_enabled": 1}),
                   self.action("update_preferences", {"blocked_terms": "news"}),
                   self.action("update_preferences", {"blocked_authors": ["x" * 121]}),
                   self.action("update_preferences", {"profile": "x" * 5001}),
                   self.action("set_item_state", {"saved": "false"}, "article-a"),
                   self.action("set_item_state", {"feedback": "unknown"}, "article-a"),
                   self.action("set_source_enabled", {"enabled": False}, "1 OR 1=1"),
                   self.action("set_source_enabled", {"enabled": False}, 1)]
        before = self.snapshot()
        for action in invalid:
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.executor.apply([action], self.context())
            self.assertEqual(self.snapshot(), before)

    def test_merged_schedule_is_validated_against_current_untargeted_time(self):
        context = self.context()
        self.store.save_settings({"morning_time": "19:00"})
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "早报时间"):
            self.executor.apply([self.action("update_schedule", {"evening_time": "18:00"})], context)
        self.assertEqual(self.snapshot(), before)

    def test_noop_has_no_undo_and_does_not_touch_rows(self):
        before = self.snapshot()
        result = self.executor.apply([self.action("set_item_state", {"saved": False}, "article-a"),
                                      self.action("update_schedule", {"morning_time": "08:00"})], self.context())
        self.assertIsNone(result["undo"])
        self.assertIn("无需修改", result["messages"][0])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.executor.apply([], self.context()), {"messages": [], "undo": None})

    def test_undo_conflict_in_one_entity_keeps_every_applied_change(self):
        result = self.executor.apply([self.action("update_preferences", {"profile": "新偏好"}),
                                      self.action("set_item_state", {"saved": True}, "article-a")], self.context())
        self.store.set_item_flags("article-a", saved=False)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "撤销未执行"):
            self.executor.undo(result["undo"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.get_settings()["profile"], "新偏好")

    def test_undo_refuses_new_invalid_time_order(self):
        result = self.executor.apply([self.action("update_schedule", {"evening_time": "23:00"})], self.context())
        self.store.save_settings({"morning_time": "22:00"})
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "早报时间"):
            self.executor.undo(result["undo"])
        self.assertEqual(self.snapshot(), before)

    def test_malformed_undo_never_updates_protected_settings(self):
        result = self.executor.apply([self.action("update_preferences", {"profile": "新偏好"})], self.context())
        baseline = self.snapshot()
        invalid = [None, {}, {"version": True, "entities": []}]
        forged = deepcopy(result["undo"])
        forged["entities"][0]["before"] = {"openai_model": "forged"}
        forged["entities"][0]["after"] = {"openai_model": self.store.get_settings()["openai_model"]}
        invalid.append(forged)
        duplicated = deepcopy(result["undo"])
        duplicated["entities"].append(deepcopy(duplicated["entities"][0]))
        invalid.append(duplicated)
        for token in invalid:
            with self.subTest(token=token), self.assertRaises(ValueError):
                self.executor.undo(token)
            self.assertEqual(self.snapshot(), baseline)

    def test_actual_sql_failure_rolls_back_prior_writes(self):
        with self.store._db() as db:
            db.execute("CREATE TRIGGER fail_article_update BEFORE UPDATE ON items BEGIN SELECT RAISE(ABORT,'test rejection'); END")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "本地保存未完成"):
            self.executor.apply([self.action("update_preferences", {"profile": "不应部分保存"}),
                                 self.action("set_item_state", {"saved": True}, "article-a")], self.context())
        self.assertEqual(self.snapshot(), before)

    def test_legacy_null_or_absent_item_flags_match_context_defaults(self):
        with self.store._db() as db:
            row = json.loads(db.execute("SELECT data FROM items WHERE id='article-a'").fetchone()[0])
            row.pop("saved")
            row["feedback"] = None
            row["read"] = None
            db.execute("UPDATE items SET data=? WHERE id='article-a'", (json.dumps(row),))
        context = self.context()
        for row in context["items"]:
            if row["id"] == "article-a":
                row["saved"] = None
        result = self.executor.apply([
            self.action("set_item_state", {"saved": True, "read": True, "feedback": "useful"}, "article-a")
        ], context)
        self.assertTrue(self.store.get_item("article-a")["read"])
        self.executor.undo(result["undo"])
        row = self.store.get_item("article-a")
        self.assertFalse(row["saved"])
        self.assertFalse(row["read"])
        self.assertEqual(row["feedback"], "")

    def test_mutable_caller_values_are_not_modified_or_retained(self):
        context = self.context()
        actions = [self.action("update_preferences", {"blocked_terms": ["标题党"]})]
        original_context, original_actions = deepcopy(context), deepcopy(actions)
        result = self.executor.apply(actions, context)
        self.assertEqual(context, original_context)
        self.assertEqual(actions, original_actions)
        actions[0]["changes"]["blocked_terms"].append("later")
        self.assertEqual(result["undo"]["entities"][0]["after"]["blocked_terms"], ["标题党"])


if __name__ == "__main__":
    unittest.main()
