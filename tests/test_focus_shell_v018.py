"""Focused reader layout contracts, independent of the selected reading theme."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from zhigeng.store import Store
from zhigeng.engine import Engine
from zhigeng.ui import MainWindow
from test_desktop_v011 import seed


class FocusShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"ai_enabled": False, "schedule_enabled": False, "autostart": False})
        self.store.set_ui_state("assistant_expanded", True)
        self.store.set_ui_state("feed_view_mode_v011", "newspaper")
        seed(self.store)
        self.key_patch = patch("zhigeng.ui.get_secret", return_value="")
        self.key_patch.start()
        self.window = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.window.resize(1000, 820)
        self.window.show()
        QTest.qWait(180)

    def tearDown(self):
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()
        self.key_patch.stop()
        self.temp.cleanup()

    def test_new_default_focus_does_not_overwrite_old_ui_preferences(self):
        self.assertTrue(self.window.reading_focus)
        self.assertTrue(all(nav.isVisible() for nav in self.window.nav_buttons))
        self.assertFalse(self.window.feed_tools.isVisible())
        self.assertFalse(self.window.assistant_panel.isVisible())
        self.assertFalse(self.window.assistant_rail.isVisible())
        self.assertEqual(self.window.view_mode.currentData(), "fitfive")
        self.assertTrue(self.store.get_ui_state("assistant_expanded"))
        self.assertEqual(self.store.get_ui_state("feed_view_mode_v011"), "newspaper")
        self.assertGreaterEqual(self.window.feed_metrics()["fully_visible"], 5)
        self.assertLessEqual(self.window.feed_scroll.width(), 900)
        if self.app.platformName() == "windows":
            folder = Path("artifacts/desktop-v018")
            folder.mkdir(parents=True, exist_ok=True)
            self.assertTrue(self.window.grab().save(str(folder / "focus-reader-window.png")))

    def test_hidden_functions_are_reachable_through_menu_and_small_ai_control(self):
        actions = {a.text(): a for a in self.window.reading_menu.actions()}
        for title, index in (("我的收藏", 1), ("信息来源", 2), ("偏好与推送", 3), ("我的简报", 0)):
            actions[title].trigger()
            self.assertEqual(self.window.stack.currentIndex(), index)
        self.window.feed_tools_action.trigger()
        self.assertTrue(self.window.feed_tools.isVisible())
        self.window.feed_tools_action.trigger()
        self.assertFalse(self.window.feed_tools.isVisible())
        self.window.focus_assistant_button.click()
        self.assertTrue(self.window.assistant_panel.isVisible())
        self.window.focus_assistant_button.click()
        self.assertFalse(self.window.assistant_panel.isVisible())
        self.assertFalse(self.window.assistant_rail.isVisible())
        self.assertFalse(self.store.get_ui_state("focus_assistant_expanded_v018"))
        self.assertTrue(self.store.get_ui_state("assistant_expanded"))

    def test_reader_directory_and_tools_remain_available_when_folded(self):
        with patch.object(self.window, "fetch_article_summary"):
            self.window.open_article("acceptance-00")
        reader = self.window._reader_dialog
        QTest.qWait(80)
        self.assertFalse(reader.article_index.isVisible())
        self.assertFalse(reader.reader_tools.isVisible())
        reader.directory_button.click()
        self.assertTrue(reader.article_index.isVisible())
        reader.directory_button.click()
        self.assertFalse(reader.article_index.isVisible())
        if self.app.platformName() == "windows":
            folder = Path("artifacts/desktop-v018")
            folder.mkdir(parents=True, exist_ok=True)
            self.assertTrue(self.window.grab().save(str(folder / "focus-expanded-reading.png")))
        self.assertIn("AI 重新整理", [a.text() for a in reader.more_button.menu().actions()])
        self.assertIn("与 AI 聊聊", [a.text() for a in reader.more_button.menu().actions()])
        reader.back_button.click()
        QTest.qWait(80)
        self.assertIsNone(self.window._reader_dialog)
        self.assertEqual(self.window.stack.currentIndex(), 0)

    def test_share_copies_only_existing_public_article_url(self):
        self.window.copy_article_link("acceptance-00")
        self.assertEqual(QApplication.clipboard().text(), "https://example.org/qa/0")
        QApplication.clipboard().setText("keep")
        self.window.copy_article_link("missing")
        self.assertEqual(QApplication.clipboard().text(), "keep")

    def test_verification_removed_and_other_reader_tools_retained(self):
        for provider in ("openai", "deepseek"):
            self.store.save_settings({"ai_provider": provider})
            with patch.object(self.window, "fetch_article_summary"):
                self.window.open_article("acceptance-00")
            reader = self.window._reader_dialog
            self.assertFalse(hasattr(reader, "verify_button"))
            self.assertFalse(hasattr(reader, "verify_action"))
            self.assertFalse(hasattr(reader, "verify_requested"))
            self.assertFalse(hasattr(self.window, "verify_article"))
            self.assertFalse(hasattr(self.window, "show_verification"))
            actions = reader.more_button.menu().actions()
            self.assertFalse(any("核查" in action.text() for action in actions))
            self.assertTrue(any("原文" in action.text() for action in actions))
            self.assertTrue(any("整理" in action.text() for action in actions))
            self.assertTrue(hasattr(reader, "commentary_button"))
            self.window._set_busy(True)
            self.window._set_busy(False)
            reader.back_button.click()

    def test_vote_buttons_toggle_feedback_without_opening_article(self):
        def card():
            return next(self.window.feed_layout.itemAt(i).widget() for i in range(self.window.feed_layout.count())
                        if self.window.feed_layout.itemAt(i).widget() is not None
                        and self.window.feed_layout.itemAt(i).widget().property("articleId") == "acceptance-00")
        for button_name, value in (("like_button", "useful"), ("dislike_button", "less")):
            getattr(card(), button_name).click()
            self.assertEqual(self.store.get_item("acceptance-00")["feedback"], value)
            getattr(card(), button_name).click()
            self.assertEqual(self.store.get_item("acceptance-00")["feedback"], "")
            self.assertIsNone(self.window._reader_dialog)
