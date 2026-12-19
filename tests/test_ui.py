"""Meaningful UI flows with local persistence; no external calls or system changes."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch, Mock

from PySide6.QtCore import QTime, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QLabel, QPushButton
from PySide6.QtGui import QAction

from zhigeng.store import Store
from zhigeng.engine import Engine
from zhigeng.ui import MainWindow, SourceDialog, Worker, open_url, pretty_time


READABLE_TEST_MATERIAL = "本地测试材料介绍公共图书馆的周末延时开放安排，新增晚间阅览时段，借还书服务照常运行，读者可以在工作结束后前往阅读。"


class DesktopFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.secret_values = {}
        self.secret_reader = patch("zhigeng.ui.get_secret", side_effect=lambda name: self.secret_values.get(name, ""))
        self.secret_reader.start()
        self.addCleanup(self.secret_reader.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.engine = Engine(self.store)
        self.window = MainWindow(self.store, self.engine, auto_start=False)

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def test_edit_schedule_and_profile_persists_without_system_mutation(self):
        self.window.morning_time.setTime(QTime(7, 45))
        self.window.evening_time.setTime(QTime(21, 15))
        self.window.profile_edit.setPlainText("希望了解世界，也关注数据处理")
        self.window.blocked_terms.setPlainText("重复标题\n  恐吓式文案  \n")
        with patch("zhigeng.ui.set_autostart") as startup:
            self.assertTrue(self.window.save_preferences(show_message=False))
            startup.assert_not_called()
        settings = Store(Path(self.temp.name)).get_settings()
        self.assertEqual((settings["morning_time"], settings["evening_time"]), ("07:45", "21:15"))
        self.assertEqual(settings["blocked_terms"], ["重复标题", "恐吓式文案"])
        self.assertIn("07:45", self.window.schedule_label.text())

    def test_invalid_time_does_not_save(self):
        self.window.morning_time.setTime(QTime(22, 0))
        self.window.evening_time.setTime(QTime(9, 0))
        with patch("zhigeng.ui.QMessageBox.warning") as warning:
            self.assertFalse(self.window.save_preferences(show_message=False))
            warning.assert_called_once()
        self.assertEqual(self.store.get_settings()["morning_time"], "08:00")

    def test_feedback_and_favorites_persist(self):
        iid = self.engine.import_article("数据转换示例", "https://example.org/article", "本地UI测试内容，不作为真实新闻。", "个人发展")
        self.store.set_item_flags(iid, saved=False)
        self.window.toggle_saved(iid)
        self.assertTrue(self.store.get_item(iid)["saved"])
        self.window.feedback(iid, "less")
        self.assertEqual(self.store.get_item(iid)["feedback"], "less")
        self.window.feedback(iid, "")
        self.assertEqual(self.store.get_item(iid)["feedback"], "")
        self.assertIn("1", self.window.saved_meta.text())

    def test_empty_keys_never_overwrite_credentials(self):
        with patch("zhigeng.ui.set_secret") as write:
            self.assertTrue(self.window.save_preferences(show_message=False))
            write.assert_not_called()

    def test_invalid_model_never_changes_credentials_or_startup(self):
        self.window._allow_system_changes = True
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        self.window.model_edit.setText("deepseek v4")
        self.window.deepseek_key.setText("synthetic-not-a-key")
        with patch("zhigeng.ui.set_secret") as secret, patch("zhigeng.ui.set_autostart") as startup, patch("zhigeng.ui.QMessageBox.warning"):
            self.assertFalse(self.window.save_preferences(show_message=False))
            secret.assert_not_called()
            startup.assert_not_called()
        self.assertEqual(self.window.deepseek_key.text(), "synthetic-not-a-key")
        self.assertEqual(self.store.get_settings()["ai_provider"], "openai")

    def test_late_storage_failure_reports_partial_key_update(self):
        self.window.deepseek_key.setText("synthetic-not-a-key")
        with patch("zhigeng.ui.set_secret"), patch.object(self.store, "save_settings", side_effect=OSError("模拟磁盘错误")), patch("zhigeng.ui.QMessageBox.warning") as warning:
            self.assertFalse(self.window.save_preferences(show_message=False))
            self.assertIn("已更新：DeepSeek 密钥", warning.call_args.args[2])

    def test_duplicate_slot_does_not_renotify(self):
        self.window._task_kind = "refresh"
        self.window._notify = True
        self.window.tray = Mock()
        result = {"id": "nonexistent", "status": "ready", "title": "早报", "item_ids": [], "already_completed": True}
        self.window._worker_done(result)
        self.window.tray.showMessage.assert_not_called()

    def test_url_launcher_rejects_local_and_script_urls(self):
        with patch("zhigeng.ui.QDesktopServices.openUrl") as launch:
            self.assertFalse(open_url("file:///C:/Windows/System32/cmd.exe"))
            self.assertFalse(open_url("javascript:alert(1)"))
            launch.assert_not_called()

    def test_historical_date_keeps_year(self):
        self.assertIn("2020-11-27", pretty_time("2020-11-27T08:00:00+08:00"))

    def test_provider_switch_keeps_unsaved_custom_models_independent(self):
        self.window.model_edit.setText("my-openai-model")
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        self.assertEqual(self.window.model_edit.text(), "deepseek-flash")
        self.window.model_edit.setText("my-deepseek-model")
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("openai"))
        self.assertEqual(self.window.model_edit.text(), "my-openai-model")
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        self.assertEqual(self.window.model_edit.text(), "my-deepseek-model")
        self.assertTrue(self.window.save_preferences(show_message=False))
        settings = Store(Path(self.temp.name)).get_settings()
        self.assertEqual(settings["ai_provider"], "deepseek")
        self.assertEqual(settings["openai_model"], "my-openai-model")
        self.assertEqual(settings["deepseek_model"], "my-deepseek-model")
        self.window.load_preferences()
        self.assertEqual(self.window.model_edit.text(), "my-deepseek-model")

    def test_model_directory_does_not_replace_custom_model_or_save_other_drafts(self):
        original_profile = self.store.get_settings()["profile"]
        self.window.profile_edit.setPlainText("尚未保存的偏好")
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        self.window.model_edit.setText("custom-new-model")
        self.window._task_kind = "models"
        self.window._task_model_provider = "deepseek"
        self.window._worker_done(["deepseek-flash", "another-model"])
        self.assertEqual(self.window.model_edit.text(), "custom-new-model")
        self.assertGreaterEqual(self.window.model_edit.findText("another-model"), 0)
        self.assertEqual(self.window.profile_edit.toPlainText(), "尚未保存的偏好")
        self.assertEqual(self.store.get_settings()["profile"], original_profile)
        self.assertEqual(self.store.get_settings()["ai_provider"], "openai")

    def test_model_list_uses_selected_provider_without_switching_persisted_provider(self):
        self.secret_values["deepseek"] = "synthetic-deepseek-key"
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        with patch.object(self.engine, "list_models", return_value=["deepseek-flash"]) as read:
            with patch.object(self.window, "_start_worker", side_effect=lambda fn: fn(lambda _: None)):
                self.window.fetch_models()
            read.assert_called_once_with(provider="deepseek")
        self.assertEqual(self.store.get_settings()["ai_provider"], "openai")

    def test_model_list_opens_and_clicking_choice_changes_saved_model(self):
        self.window.show()
        self.window.navigate(3)
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        self.window._task_kind = "models"
        self.window._task_model_provider = "deepseek"
        self.window._worker_done(["deepseek-flash", "deepseek-v4-pro"])
        self.app.processEvents()
        view = self.window.model_edit.view()
        self.assertTrue(view.isVisible())
        index = self.window.model_edit.model().index(self.window.model_edit.findText("deepseek-v4-pro"), 0)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(index).center())
        self.app.processEvents()
        self.assertEqual(self.window.model_edit.text(), "deepseek-v4-pro")
        self.assertTrue(self.window.save_preferences(show_message=False))
        self.assertEqual(self.store.get_settings()["deepseek_model"], "deepseek-v4-pro")
        self.assertFalse(view.isVisible())

    def test_no_key_shows_builtin_models_without_request(self):
        self.window.show()
        self.window.navigate(3)
        self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData("deepseek"))
        with patch.object(self.engine, "list_models") as request:
            self.window.fetch_models()
        self.assertGreaterEqual(self.window.model_edit.findText("deepseek-v4-pro"), 0)
        self.assertTrue(self.window.model_edit.view().isVisible())
        request.assert_not_called()
        self.assertIn("内置", self.window.model_status.text())
        self.window.model_edit.hidePopup()

    def test_model_catalog_survives_restart_without_saving_settings(self):
        self.window._task_kind = "models"
        self.window._task_model_provider = "deepseek"
        self.window._worker_done(["account-custom-model", "deepseek-flash"])
        self.window.model_edit.hidePopup()
        cache = json.loads((self.store.data_dir / "model-catalog.json").read_text())
        self.assertEqual(cache["deepseek"], ["account-custom-model", "deepseek-flash"])
        another = MainWindow(self.store, self.engine, auto_start=False)
        try:
            another.provider_combo.setCurrentIndex(another.provider_combo.findData("deepseek"))
            self.assertGreaterEqual(another.model_edit.findText("account-custom-model"), 0)
            self.assertIn("上次读取", another.model_status.text())
        finally:
            another.timer.stop()
            another.tray.hide()
            another.deleteLater()
            self.app.processEvents()

    def test_each_key_can_be_saved_independently_with_invalid_settings(self):
        original = self.store.get_settings()
        self.window.model_edit.setText("invalid model")
        self.window.profile_edit.setPlainText("保留的偏好草稿")
        for name in ("openai", "deepseek"):
            with self.subTest(name=name):
                field = self.window.key_fields[name]
                field.setText("synthetic-" + name)
                self.assertIn("待保存", self.window.key_state_labels[name].text())
                self.assertTrue(self.window.key_save_buttons[name].isEnabled())
                with patch("zhigeng.ui.set_secret", side_effect=lambda key, value: self.secret_values.__setitem__(key, value)) as save, patch.object(self.engine, "test_ai") as test, patch("zhigeng.ui.set_autostart") as startup:
                    self.window.key_save_buttons[name].click()
                save.assert_called_once_with(name, "synthetic-" + name)
                test.assert_not_called()
                startup.assert_not_called()
                self.assertEqual(field.text(), "")
                self.assertIn("已保存", self.window.key_state_labels[name].text())
                self.assertFalse(self.window.key_save_buttons[name].isEnabled())
        self.assertEqual(self.store.get_settings(), original)
        self.assertEqual(self.window.model_edit.text(), "invalid model")
        self.assertEqual(self.window.profile_edit.toPlainText(), "保留的偏好草稿")

    def test_key_save_preserves_other_key_drafts_and_resets_visibility(self):
        self.window.openai_key.setText("openai-draft")
        self.window.deepseek_key.setText("deepseek-draft")
        self.window.key_reveal_buttons["deepseek"].click()
        self.assertEqual(self.window.deepseek_key.echoMode(), QLineEdit.EchoMode.Normal)
        with patch("zhigeng.ui.set_secret", side_effect=lambda key, value: self.secret_values.__setitem__(key, value)):
            self.assertTrue(self.window.save_key("deepseek"))
        self.assertEqual(self.window.deepseek_key.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(self.window.openai_key.text(), "openai-draft")
        self.assertIn("待保存", self.window.key_state_labels["openai"].text())
        self.assertEqual(self.secret_values, {"deepseek": "deepseek-draft"})

    def test_failed_key_save_keeps_draft_without_disclosing_error_secret(self):
        self.window.deepseek_key.setText("synthetic-secret")
        with patch("zhigeng.ui.set_secret", side_effect=OSError("failed synthetic-secret")), patch("zhigeng.ui.QMessageBox.warning") as warning:
            self.assertFalse(self.window.save_key("deepseek"))
        self.assertEqual(self.window.deepseek_key.text(), "synthetic-secret")
        self.assertNotIn("synthetic-secret", str(warning.call_args))
        self.assertIn("待保存", self.window.key_state_labels["deepseek"].text())

    def test_delete_card_hides_from_digest_preserves_favorite_and_can_undo(self):
        iid = self.engine.import_article("要收藏的新闻", "https://example.org/keep", "本地测试摘录", "时事")
        self.store.set_item_flags(iid, saved=True)
        self.store.save_digest({"id": "brief-delete-card", "title": "测试简报", "created_at": "2026-11-27T08:00:00+08:00", "item_ids": [iid], "status": "ready", "slot_key": "2026-11-27:morning"})
        self.window.reload_all()
        card = self.window.article_card(self.store.get_item(iid))
        try:
            action = card.findChild(QAction, "deleteArticle_" + iid)
            self.assertIsNotNone(action)
            action.trigger()
            self.assertEqual(self.store.list_items(digest_id="brief-delete-card"), [])
            self.assertEqual([row["id"] for row in self.store.list_items(saved_only=True)], [iid])
            self.assertTrue(self.store.get_item(iid)["saved"])
            self.assertFalse(self.window.undo_delete_button.isHidden())
            self.window.undo_delete_button.click()
            self.assertEqual([row["id"] for row in self.store.list_items(digest_id="brief-delete-card")], [iid])
            self.assertTrue(self.store.get_item(iid)["saved"])
            self.assertTrue(self.window.undo_delete_button.isHidden())
        finally:
            card.deleteLater()

    def test_delete_whole_digest_retains_slot_and_favorites_then_undo_restores_selection(self):
        iid = self.engine.import_article("保留收藏", "https://example.org/whole", "本地测试摘录", "时事")
        self.store.set_item_flags(iid, saved=True)
        for id_, hour in (("older-brief", "08"), ("latest-brief", "20")):
            self.store.save_digest({"id": id_, "title": "测试简报", "created_at": f"2026-11-27T{hour}:00:00+08:00", "item_ids": [iid], "status": "ready", "slot_key": "2026-11-27:" + hour})
        self.window.reload_all()
        self.assertIsNone(self.window.selected_digest_id)
        self.assertFalse(self.window.delete_digest_button.isEnabled())
        self.window.digest_combo.setCurrentIndex(self.window.digest_combo.findData("latest-brief"))
        self.assertEqual(self.window.selected_digest_id, "latest-brief")
        self.window.delete_digest_button.click()
        self.assertIsNone(self.window.selected_digest_id)
        self.assertEqual([d["id"] for d in self.store.list_digests()], ["older-brief"])
        self.assertIn("2026-11-27:20", self.store.completed_slots())
        self.assertTrue(self.store.get_item(iid)["saved"])
        self.assertFalse(self.store.get_item(iid)["dismissed"])
        self.window.undo_delete_button.click()
        self.assertEqual(self.window.selected_digest_id, "latest-brief")
        self.assertEqual(len(self.store.list_digests()), 2)

    def test_only_latest_delete_is_undone(self):
        ids = [self.engine.import_article(str(n), "https://example.org/" + str(n), "测试摘录", "时事") for n in range(2)]
        for iid in ids:
            self.window.delete_article(iid)
        self.window.undo_last_delete()
        self.assertTrue(self.store.get_item(ids[0])["dismissed"])
        self.assertFalse(self.store.get_item(ids[1])["dismissed"])
        self.window.undo_last_delete()
        self.assertTrue(self.store.get_item(ids[0])["dismissed"])

    def test_empty_feed_has_no_delete_current_issue_action(self):
        self.assertFalse(self.window.delete_digest_button.isEnabled())
        self.window.delete_current_digest()
        self.assertIsNone(self.window._last_deleted)

    def test_deepseek_key_has_independent_storage_target(self):
        self.window.deepseek_key.setText("test-deepseek-key-not-real")
        self.window.openai_key.setText("test-openai-key-not-real")
        with patch("zhigeng.ui.set_secret") as save:
            self.assertTrue(self.window.save_preferences(show_message=False))
            self.assertCountEqual(save.call_args_list, [unittest.mock.call("openai", "test-openai-key-not-real"), unittest.mock.call("deepseek", "test-deepseek-key-not-real")])
        self.assertEqual(self.window.deepseek_key.text(), "")
        self.assertEqual(self.window.openai_key.text(), "")

    def test_both_providers_have_no_verification_ui_or_request_path(self):
        from zhigeng.reader_view import ArticleReaderDialog
        with patch.object(self.window, "_start_worker") as network:
            for provider in ("openai", "deepseek"):
                self.window.provider_combo.setCurrentIndex(self.window.provider_combo.findData(provider))
                self.assertNotIn("核查", self.window.provider_hint.text())
                self.assertFalse(hasattr(self.window, "verify_article"))
                self.assertFalse(hasattr(self.window, "show_verification"))
                self.assertFalse(hasattr(ArticleReaderDialog, "verify_requested"))
            network.assert_not_called()

    def test_worker_redacts_deepseek_secret_from_errors(self):
        def fail(progress):
            raise ValueError("remote error test-secret-deepseek")
        worker = Worker(fail)
        messages = []
        worker.failed.connect(messages.append)
        with patch("zhigeng.ui.get_secret", side_effect=lambda name: "test-secret-deepseek" if name == "deepseek" else ""):
            worker.run()
        self.assertEqual(len(messages), 1)
        self.assertNotIn("test-secret-deepseek", messages[0])
        self.assertIn("已隐藏密钥", messages[0])

    def _visible_brief_ids(self):
        result = []
        for index in range(self.window.feed_layout.count()):
            widget = self.window.feed_layout.itemAt(index).widget()
            if widget and widget.objectName() == "card":
                result.append(str(widget.property("articleId")))
        return result

    def _add_brief(self, id_, ids, hour="08", day="27"):
        digest = {"id": id_, "title": "测试简报", "created_at": f"2026-11-{day}T{hour}:00:00+08:00", "item_ids": ids, "status": "ready", "slot_key": "", "ai_status": "测试整理"}
        self.store.save_digest(digest)
        return digest

    def test_new_brief_keeps_previous_briefs_in_default_feed(self):
        old = self.engine.import_article("第一份内容", "https://example.org/old", READABLE_TEST_MATERIAL)
        new = self.engine.import_article("第二份内容", "https://example.org/new", READABLE_TEST_MATERIAL)
        raw = self.engine.import_article("只抓取未入选", "https://example.org/raw", "候选内容")
        self._add_brief("first", [old])
        self.window.reload_all()
        self.assertEqual(self._visible_brief_ids(), [old])
        result = self._add_brief("second", [new], "20")
        self.window._task_kind = "refresh"
        self.window._worker_done(result)
        self.assertIsNone(self.window.selected_digest_id)
        self.assertEqual(self.window.digest_combo.currentText(), "全部简报")
        self.assertEqual(self._visible_brief_ids(), [new, old])
        self.assertNotIn(raw, self._visible_brief_ids())
        self.assertEqual(len(self.store.list_digests()), 2)

    def test_read_toggle_preserves_card_position(self):
        first = self.engine.import_article("第一条", "https://example.org/read-first", READABLE_TEST_MATERIAL)
        second = self.engine.import_article("第二条", "https://example.org/read-second", READABLE_TEST_MATERIAL)
        self._add_brief("reading", [first, second])
        self.window.reload_all()
        original = self._visible_brief_ids()
        self.window.toggle_read(original[0])
        self.assertEqual(self._visible_brief_ids(), original)
        self.assertTrue(self.store.get_item(original[0])["read"])
        self.window.toggle_read(original[0])
        self.assertEqual(self._visible_brief_ids(), original)

    def test_load_more_history_preserves_order_without_skipping_after_read(self):
        ids = [self.engine.import_article(f"历史{i}", f"https://example.org/history-{i}", READABLE_TEST_MATERIAL) for i in range(75)]
        self._add_brief("long-history", ids)
        self.window.reload_all()
        initial = self._visible_brief_ids()
        self.assertEqual(len(initial), 60)
        self.window.toggle_read(initial[0])
        self.window.load_more_briefs()
        shown = self._visible_brief_ids()
        self.assertEqual(len(shown), 75)
        self.assertEqual(set(shown), set(ids))
        self.assertEqual(shown[:len(initial)], initial)

    def test_issue_selector_contains_history_beyond_thirty_issues(self):
        iid = self.engine.import_article("历史内容", "https://example.org/many-issues", READABLE_TEST_MATERIAL)
        for index in range(42):
            self._add_brief(f"issue-{index}", [iid])
        self.window.reload_all()
        self.assertEqual(self.window.digest_combo.count(), 43)
        self.assertGreater(self.window.digest_combo.findData("issue-0"), 0)

    def test_long_summary_is_shown_beyond_old_280_character_cutoff(self):
        iid = self.engine.import_article("详读内容", "https://example.org/long", "来源正文")
        item = self.store.get_item(iid)
        item["ai_summary"] = "正文" * 220 + "\n第二段包含关键背景。"
        card = self.window.article_card(item)
        body = next(w for w in card.findChildren(QLabel) if w.objectName() == "body")
        self.assertEqual(body.text(), item["ai_summary"])
        self.assertIn("详读", [w.text() for w in card.findChildren(QLabel)])
        card.deleteLater()

    def test_fetch_button_fetches_network_pipeline_and_prevents_duplicate_work(self):
        with patch.object(self.engine, "refresh", return_value={}) as refresh, patch.object(self.window, "_start_worker", side_effect=lambda fn: fn(lambda _: None)):
            self.window.focus_fetch_button.click()
            refresh.assert_called_once()
            self.window._set_busy(True)
            self.assertFalse(self.window.focus_fetch_button.isEnabled())
            self.assertFalse(self.window.fetch_action.isEnabled())
            self.window.focus_fetch_button.click()
            refresh.assert_called_once()
            self.window._set_busy(False)

    def test_unlimited_ai_ui_without_retired_source_controls(self):
        self.assertFalse(hasattr(self.window, "ai_calls"))
        self.assertTrue(self.window.save_preferences(show_message=False))
        iid = self.engine.import_article("自动检索", "https://example.org/zhihu-state", READABLE_TEST_MATERIAL)
        digest = self._add_brief("zhihu-state", [iid])
        digest["zhihu_status"] = "知乎自动检索 · 3 个主题 · 12 条结果"
        self.store.save_digest(digest)
        self.window.reload_all()
        self.assertNotIn("知乎", self.window.feed_meta.text())
        self.assertEqual(set(self.window.key_fields), {"openai", "deepseek"})
        self.assertEqual(len(self.window.nav_buttons), 4)


if __name__ == "__main__":
    unittest.main()
