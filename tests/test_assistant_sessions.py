"""Durable global chats and lossless, one-time migration of article chats."""
from pathlib import Path
import tempfile
import unittest

from zhigeng.store import Store


class AssistantSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.store = Store(self.path)

    def test_sessions_messages_and_last_state_survive_restart(self):
        first = self.store.create_assistant_session()
        second = self.store.create_assistant_session("阅读札记")
        self.store.add_assistant_message(first["id"], "user", "谈谈机器人实际应用")
        self.store.add_assistant_message(first["id"], "assistant", "可以先看近期应用案例。")
        self.store.add_assistant_message(first["id"], "system", "已保存阅读偏好")
        self.store.add_assistant_message(second["id"], "user", "另一段对话")
        self.store.set_ui_state("assistant_session", second["id"])
        self.store.set_ui_state("assistant_expanded", False)
        self.store.set_ui_state("assistant_width", 460)
        self.store.set_ui_state("assistant_drafts", {first["id"]: "没发出的草稿"})
        again = Store(self.path)
        self.assertEqual(again.list_assistant_messages(first["id"]), self.store.list_assistant_messages(first["id"]))
        self.assertEqual([row["role"] for row in again.list_assistant_messages(first["id"])], ["user", "assistant", "system"])
        self.assertEqual(len(again.list_assistant_messages(second["id"])), 1)
        self.assertEqual(again.get_ui_state("assistant_session"), second["id"])
        self.assertFalse(again.get_ui_state("assistant_expanded"))
        self.assertEqual(again.get_ui_state("assistant_width"), 460)
        self.assertEqual(again.get_ui_state("assistant_drafts"), {first["id"]: "没发出的草稿"})

    def test_first_user_message_names_only_untitled_session(self):
        session = self.store.create_assistant_session()
        self.store.add_assistant_message(session["id"], "system", "欢迎")
        first = "  请调整\n我的阅读偏好  " + "机器人应用" * 12
        self.store.add_assistant_message(session["id"], "user", first)
        title = next(row["title"] for row in self.store.list_assistant_sessions() if row["id"] == session["id"])
        self.assertEqual(title, " ".join(first.split())[:32])
        self.store.add_assistant_message(session["id"], "user", "这个不应改标题")
        self.assertEqual(self.store.list_assistant_sessions()[0]["title"], title)
        custom = self.store.create_assistant_session("自定标题")
        self.store.add_assistant_message(custom["id"], "user", "首条消息")
        self.assertEqual(next(row["title"] for row in self.store.list_assistant_sessions() if row["id"] == custom["id"]), "自定标题")

    def test_unknown_sessions_or_invalid_messages_do_not_create_records(self):
        with self.assertRaises(ValueError):
            self.store.add_assistant_message("missing", "user", "hello")
        session = self.store.create_assistant_session()
        for role, content in (("tool", "x"), ("user", " "), ("assistant", 123), ("system", "x" * 64001)):
            with self.subTest(role=role), self.assertRaises(ValueError):
                self.store.add_assistant_message(session["id"], role, content)
        self.assertEqual(self.store.list_assistant_messages(session["id"]), [])

    def test_all_messages_remain_in_database_without_a_display_cap(self):
        session = self.store.create_assistant_session()
        for index in range(105):
            self.store.add_assistant_message(session["id"], "user" if index % 2 == 0 else "assistant", f"message {index}")
        rows = Store(self.path).list_assistant_messages(session["id"])
        self.assertEqual(len(rows), 105)
        self.assertEqual((rows[0]["content"], rows[-1]["content"]), ("message 0", "message 104"))

    def test_legacy_article_chats_migrate_once_without_deleting_originals(self):
        self.store.put_items([{"id": "legacy-article", "title": "历史文章标题", "summary": "历史摘要", "fetched_at": "2026-11-28T08:00:00+08:00"}])
        old = [{"role": role, "content": text, "created_at": "2026-11-28T08:00:00+08:00"}
               for role, text in (("user", "旧问题"), ("assistant", "旧回答"), ("system", "旧修改结果"))]
        with self.store._db() as db:
            db.executemany("INSERT INTO discussions(item_id,role,content,created_at) VALUES (?,?,?,?)",
                           [("legacy-article", row["role"], row["content"], row["created_at"]) for row in old])
        migrated = Store(self.path)
        sid = "article-legacy-article"
        self.assertEqual(migrated.list_assistant_messages(sid), old)
        self.assertEqual(migrated.list_assistant_sessions()[0]["title"], "历史文章标题")
        migrated.add_assistant_message(sid, "user", "新版接着聊")
        again = Store(self.path)
        self.assertEqual(len(again.list_assistant_messages(sid)), 4)
        self.assertEqual(len(again.list_assistant_sessions()), 1)
        with again._db() as db:
            originals = db.execute("SELECT role,content,created_at FROM discussions WHERE item_id=? ORDER BY id", ("legacy-article",)).fetchall()
        self.assertEqual(originals, [(row["role"], row["content"], row["created_at"]) for row in old])

    def test_legacy_chat_without_article_is_still_recoverable(self):
        with self.store._db() as db:
            db.execute("INSERT INTO discussions(item_id,role,content,created_at) VALUES (?,?,?,?)",
                       ("removed-article", "user", "保留历史对话", "2026-11-28T08:00:00+08:00"))
        again = Store(self.path)
        self.assertEqual(again.list_assistant_sessions()[0]["title"], "历史文章对话")
        self.assertEqual(again.list_assistant_messages("article-removed-article")[0]["content"], "保留历史对话")


if __name__ == "__main__":
    unittest.main()
