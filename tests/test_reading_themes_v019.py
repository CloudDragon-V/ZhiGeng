"""Theme and quiet-feedback acceptance with isolated storage and mocked transport."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch, Mock

from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from zhigeng import ai, credentials
from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow
from zhigeng.reading_theme import PALETTES, ThemeSurface, quiet_feedback
from test_desktop_v011 import seed

THEMES = ("desk", "sky", "stars", "plain")


def contrast(a, b):
    def luminance(value):
        color = QColor(value)
        values = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
                  for v in (color.redF(), color.greenF(), color.blueF())]
        return sum(a * b for a, b in zip(values, (.2126, .7152, .0722)))
    first, second = sorted((luminance(a), luminance(b)))
    return (second + .05) / (first + .05)


class ReadingThemeTests(unittest.TestCase):
    evidence = []

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zhigeng-theme-qa-")
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"ai_enabled": False, "schedule_enabled": False, "autostart": False})
        seed(self.store)
        self.guards = [patch.object(credentials, "PREFIX", "ZhiGeng-QA/theme-" + uuid.uuid4().hex + "/"),
                       patch("zhigeng.ui.get_secret", return_value=""),
                       patch.object(credentials, "get_secret", return_value=""),
                       patch.object(ai, "urlopen", side_effect=AssertionError("Live model request blocked in theme QA"))]
        for guard in self.guards:
            guard.start()
        self.engine = Engine(self.store)
        self.window = MainWindow(self.store, self.engine, auto_start=False)
        self.window._allow_system_changes = False
        self.window.resize(1200, 850)
        self.window.show()
        self.releases = []
        self.settle()

    def tearDown(self):
        for release in self.releases:
            release.set()
        if self.window.worker:
            self.window.worker.wait(4000)
        deadline = time.monotonic() + 4
        while self.window.assistant_panel.busy and time.monotonic() < deadline:
            QTest.qWait(10)
        self.settle()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()
        for guard in reversed(self.guards):
            guard.stop()
        self.temp.cleanup()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(35)
        deadline = time.monotonic() + 2
        while self.window._position_pending and time.monotonic() < deadline:
            QTest.qWait(5)
        self.app.processEvents()

    def wait_for(self, predicate, timeout=5000):
        deadline = time.monotonic() + timeout / 1000
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(predicate(), "Timed out waiting for UI state")

    def cards(self):
        layout = self.window.feed_layout
        return [layout.itemAt(i).widget() for i in range(layout.count())
                if layout.itemAt(i).widget() and layout.itemAt(i).widget().property("articleId")]

    def card(self, key="acceptance-01"):
        return next(card for card in self.cards() if card.property("articleId") == key)

    def test_default_and_menu_selection_survive_restart_without_business_changes(self):
        self.assertEqual(self.window.reading_theme_id, "desk")
        before = (self.store.get_settings(), self.store.list_items(limit=200))
        self.assertEqual(set(self.window.theme_actions), set(THEMES))
        for theme in THEMES:
            self.window.theme_actions[theme].trigger()
            self.settle()
            self.assertEqual(self.window.reading_theme_id, theme)
            self.assertTrue(self.window.theme_actions[theme].isChecked())
            self.assertEqual(self.store.get_ui_state("reading_theme_v019"), theme)
            self.assertFalse(self.window.statusBar().currentMessage())
            self.assertEqual((self.store.get_settings(), self.store.list_items(limit=200)), before)
        restored = MainWindow(Store(Path(self.temp.name)), Engine(self.store), auto_start=False)
        try:
            self.assertEqual(restored.reading_theme_id, "plain")
        finally:
            restored.timer.stop()
            restored.tray.hide()
            restored.deleteLater()
            self.app.processEvents()

    def test_switch_preserves_feed_anchor_and_assistant_draft(self):
        self.window.set_assistant_visible(True)
        self.window.assistant_panel.input.setPlainText("这篇文章后面继续讨论，保留这段草稿。")
        self.settle()
        bar = self.window.feed_scroll.verticalScrollBar()
        target = self.card("acceptance-08")
        bar.setValue(target.y() + 15)
        self.settle()
        before = self.card("acceptance-08").mapTo(self.window.feed_scroll.viewport(), QPoint()).y()
        ids = [card.property("articleId") for card in self.cards()]
        for theme in THEMES:
            self.window.set_reading_theme(theme)
            self.settle()
            self.assertEqual(ids, [card.property("articleId") for card in self.cards()])
            self.assertAlmostEqual(self.card("acceptance-08").mapTo(self.window.feed_scroll.viewport(), QPoint()).y(), before, delta=3)
            self.assertEqual(self.window.assistant_panel.input.toPlainText(), "这篇文章后面继续讨论，保留这段草稿。")

    def test_switch_preserves_open_article_and_text_scroll(self):
        key = "acceptance-01"
        # Short originals deliberately take precedence over a cached long summary.
        story = "\n".join(f"第{i}段，河岸上的旅人坐在石阶上，看着一艘艘船经过桥洞，街灯次第亮起。" for i in range(180))
        self.store.update_article_content(key, dict(article_content=story, article_content_scope="source_full_text"))
        self.store.update_item_ai(key, story[:1900], "时事")
        with patch.object(self.window, "fetch_article_summary"):
            self.window.open_article(key)
        self.settle()
        reader = self.window._reader_dialog
        bar = reader.browser.verticalScrollBar()
        self.assertGreater(bar.maximum(), 500)
        bar.setValue(350)
        before = bar.value()
        original = reader.browser.toPlainText()
        for theme in THEMES:
            self.window.set_reading_theme(theme)
            self.settle()
            self.assertIs(self.window._reader_dialog, reader)
            self.assertEqual(reader.item_id, key)
            self.assertEqual(reader.browser.toPlainText(), original)
            self.assertAlmostEqual(bar.value(), before, delta=3)

    def test_all_themes_keep_five_rows_and_readable_zoom(self):
        records = []
        for theme in THEMES:
            self.window.set_reading_theme(theme)
            for width, height in ((920, 650), (1200, 850)):
                self.window.resize(width, height)
                previous = None
                for zoom in (70, 100, 130):
                    self.window.set_reading_zoom(zoom)
                    self.window.feed_scroll.verticalScrollBar().setValue(0)
                    self.settle()
                    metrics = self.window.feed_metrics()
                    self.assertGreaterEqual(metrics["fully_visible"], 5)
                    for card in metrics["cards"]:
                        self.assertLessEqual(card["content_height"], card["height"])
                    current = (metrics["cards"][0]["title_size"], metrics["cards"][0]["summary_size"])
                    if previous:
                        self.assertGreaterEqual(current[0], previous[0])
                        self.assertGreaterEqual(current[1], previous[1])
                    previous = current
                    records.append({"theme": theme, "width": width, "height": height, "zoom": zoom,
                                    "fully_visible": metrics["fully_visible"]})
        type(self).evidence.append({"check": "four_theme_density", "records": records})

    def test_copy_and_bookmark_show_real_visual_success_without_success_text(self):
        for theme in THEMES:
            self.window.set_reading_theme(theme)
            self.settle()
            self.card().share_button.click()
            self.assertEqual(QApplication.clipboard().text(), "https://example.org/qa/1")
            self.assertEqual(self.card().share_button.property("feedbackState"), "success")
            self.assertFalse(self.window.statusBar().currentMessage())
            before = bool(self.store.get_item("acceptance-01").get("saved"))
            self.card().save_button.click()
            self.settle()
            self.assertEqual(bool(self.store.get_item("acceptance-01").get("saved")), not before)
            self.assertIsNone(self.window._reader_dialog)
            self.assertFalse(self.window.statusBar().currentMessage())

    def test_plain_has_no_pattern_and_starry_text_retains_contrast(self):
        surface = ThemeSurface("plain")
        surface.resize(320, 240)
        surface.show()
        try:
            self.app.processEvents()
            image = surface.grab().toImage()
            self.assertTrue(all(image.pixelColor(x, y) == QColor("#ffffff")
                                for x in range(0, 320, 8) for y in range(0, 240, 8)))
            hashes = []
            for theme in THEMES:
                surface.set_reading_theme(theme)
                self.app.processEvents()
                painted = surface.grab().toImage()
                hashes.append(bytes(painted.constBits()))
            self.assertEqual(len(set(hashes)), 4)
            ratios = {role: contrast(PALETTES["stars"][role], PALETTES["stars"]["paper"])
                      for role in ("ink", "muted", "accent", "success", "error")}
            self.assertTrue(all(ratio >= 4.5 for ratio in ratios.values()), ratios)
            for theme in THEMES:
                self.window.set_reading_theme(theme)
                native = self.window.assistant_panel.input.palette()
                for foreground, background in ((QPalette.ColorRole.PlaceholderText, QPalette.ColorRole.Base),
                                               (QPalette.ColorRole.HighlightedText, QPalette.ColorRole.Highlight),
                                               (QPalette.ColorRole.ToolTipText, QPalette.ColorRole.ToolTipBase)):
                    self.assertGreaterEqual(contrast(native.color(foreground), native.color(background)), 4.5,
                                            (theme, foreground, background))
            type(self).evidence.append({"check": "plain_uniform_and_stars_contrast", "contrast": ratios})
        finally:
            surface.hide()
            surface.deleteLater()

    def test_success_feedback_expires_without_old_messages_after_repaint(self):
        button = self.card().share_button
        before = button.text()
        quiet_feedback(button, "success", timeout=80)
        self.assertEqual(button.property("feedbackState"), "success")
        self.window.set_reading_theme("stars")
        self.assertEqual(button.text(), before)
        self.assertEqual(button.property("feedbackState"), "success")
        self.wait_for(lambda: not button.property("feedbackState"))
        self.assertEqual(button.text(), before)
        self.assertFalse(self.window.statusBar().currentMessage())

    def test_copy_failure_never_displays_success_or_replaces_clipboard(self):
        QApplication.clipboard().setText("preserve clipboard")
        self.window.copy_article_link("missing")
        self.assertEqual(QApplication.clipboard().text(), "preserve clipboard")
        self.assertTrue(self.window.statusBar().currentMessage())

    def test_actual_store_failure_does_not_mark_bookmark_success(self):
        before = self.store.get_item("acceptance-01")
        with patch.object(self.store, "set_item_flags", side_effect=OSError("synthetic storage error")):
            self.window.toggle_saved("acceptance-01")
        self.assertEqual(self.store.get_item("acceptance-01"), before)
        self.assertNotEqual(self.card().save_button.property("feedbackState"), "success")
        self.assertTrue(self.window.statusBar().currentMessage())

    def test_preference_save_commits_before_success_and_reports_failure(self):
        for theme in THEMES:
            self.window.set_reading_theme(theme)
            expected = "主题验收偏好：" + theme
            self.window.profile_edit.setPlainText(expected)
            with patch("zhigeng.ui.QMessageBox.information") as success_dialog:
                self.window.save_settings_button.click()
                success_dialog.assert_not_called()
            self.assertEqual(self.store.get_settings()["profile"], expected)
            self.assertEqual(self.window.save_settings_button.property("feedbackState"), "success")
            self.assertFalse(self.window.statusBar().currentMessage())
            self.window.render_feed()
            self.settle()
            self.assertFalse(self.window.statusBar().currentMessage())
        before = self.store.get_settings()
        self.window.profile_edit.setPlainText("这次保存应失败")
        with patch.object(self.store, "save_settings", side_effect=OSError("模拟写入失败")), patch("zhigeng.ui.QMessageBox.warning") as failure_dialog:
            self.window.save_settings_button.click()
            failure_dialog.assert_called_once()
        self.assertEqual(self.store.get_settings(), before)
        self.assertEqual(self.window.save_settings_button.property("feedbackState"), "failed")

    def test_key_save_reports_mocked_commit_and_keeps_draft_after_failure(self):
        vault = {}
        for provider in ("openai", "deepseek"):
            field = self.window.key_fields[provider]
            button = self.window.key_save_buttons[provider]
            field.setText("fixture-never-real-credential")
            with patch("zhigeng.ui.set_secret", side_effect=lambda name, value: vault.__setitem__(name, value)) as write, patch("zhigeng.ui.get_secret", side_effect=lambda name: vault.get(name, "")):
                button.click()
                write.assert_called_once_with(provider, "fixture-never-real-credential")
            self.assertEqual(vault[provider], "fixture-never-real-credential")
            self.assertFalse(field.text())
            self.assertEqual(button.property("feedbackState"), "success")
            self.assertFalse(self.window.statusBar().currentMessage())
            field.setText("failed-fixture-draft")
            with patch("zhigeng.ui.set_secret", side_effect=OSError("mocked vault failure")), patch("zhigeng.ui.QMessageBox.warning") as warning:
                button.click()
                warning.assert_called_once()
            self.assertEqual(field.text(), "failed-fixture-draft")
            self.assertEqual(vault[provider], "fixture-never-real-credential")
            self.assertEqual(button.property("feedbackState"), "failed")

    def test_refresh_busy_success_and_failure_are_distinct(self):
        release = threading.Event()
        self.releases.append(release)
        result = self.store.get_digest("acceptance-issue")
        def delayed(**kwargs):
            release.wait(4)
            return result
        with patch.object(self.engine, "refresh", side_effect=delayed):
            self.window.focus_fetch_button.click()
            self.assertTrue(self.window.busy)
            self.assertEqual(self.window.focus_fetch_button.property("feedbackState"), "busy")
            release.set()
            self.wait_for(lambda: not self.window.busy)
        self.assertEqual(self.window.focus_fetch_button.property("feedbackState"), "success")
        self.assertFalse(self.window.statusBar().currentMessage())
        with patch.object(self.engine, "refresh", side_effect=RuntimeError("测试网络未连通")):
            self.window.focus_fetch_button.click()
            self.wait_for(lambda: not self.window.busy)
        self.assertEqual(self.window.focus_fetch_button.property("feedbackState"), "failed")
        self.assertIn("未", self.window.statusBar().currentMessage())

    def test_scheduled_digest_notification_is_not_silenced(self):
        result = self.store.get_digest("acceptance-issue")
        with patch.object(self.engine, "refresh", return_value=result), patch.object(self.window.tray, "showMessage") as notification:
            self.window.fetch_briefs(slot_key="2026-12-01:evening", notify=True)
            self.wait_for(lambda: not self.window.busy)
            notification.assert_called_once()

    def test_switch_during_stream_keeps_same_bubble_and_complete_answer(self):
        panel = self.window.assistant_panel
        self.window.set_assistant_visible(True)
        gate = threading.Event()
        self.releases.append(gate)
        def reply(*args, on_text, **kwargs):
            on_text("先到的分析。")
            gate.wait(8)
            on_text("先到的分析。后续影响继续补充。")
            return {"reply": "先到的分析。后续影响继续补充。", "actions": []}
        panel.service = Mock()
        panel.service.reply.side_effect = reply
        panel.input.setPlainText("解释一下这条消息。")
        panel.send_message()
        self.wait_for(lambda: panel._stream_body is not None and "先到" in panel._stream_body.text())
        body = panel._stream_body
        for theme in THEMES:
            self.window.set_reading_theme(theme)
            self.settle()
            self.assertIs(panel._stream_body, body)
            self.assertIn("先到的分析。", body.text())
            self.assertTrue(panel.busy)
        gate.set()
        self.wait_for(lambda: not panel.busy)
        self.assertIs(panel._stream_body, body)
        self.assertEqual(body.text(), "先到的分析。后续影响继续补充。")
        self.assertEqual(body.property("streamState"), "complete")
        self.assertTrue(any(row["role"] == "assistant" for row in self.store.list_assistant_messages(panel.current_session_id)))

    @classmethod
    def tearDownClass(cls):
        if cls.app.platformName() == "windows":
            folder = Path(__file__).resolve().parents[1] / "artifacts/desktop-v019"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "native-theme-acceptance.json").write_text(json.dumps({
                "platform": cls.app.platformName(), "model_network": "mocked and blocked", "checks": cls.evidence,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
