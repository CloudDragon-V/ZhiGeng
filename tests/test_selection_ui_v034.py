"""Exercise the real Qt reader controls, context filter, and page transitions."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QContextMenuEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton

from test_reader_speech_v034 import SilentVoice
from zhigeng.engine import Engine
from zhigeng.reader_speech import selected_text
from zhigeng.reading_policy import translation_fields, translation_source
from zhigeng.store import Store, now_iso
from zhigeng.ui import MainWindow


ENGLISH = "The train crossed the old bridge.\nA small bird flew over the river as the sun came up."
CHINESE = "火车驶过了那座老桥。\n太阳升起时，一只小鸟从河面上飞过。"


class ReaderSelectionUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        self.secret = self.enterContext(patch("zhigeng.credentials.get_secret", return_value=""))
        self.model = self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("unexpected AI call")))
        self.enterContext(patch("zhigeng.engine.fetch_article_content", side_effect=AssertionError("unexpected network")))
        self.clipboard = self.enterContext(patch("zhigeng.reader_speech.QApplication")).clipboard.return_value
        self.voices = []

        def silent(parent):
            self.voices.append(SilentVoice(parent))
            return self.voices[-1]

        self.enterContext(patch("zhigeng.reader_speech._system_engine", side_effect=silent))
        self.store = store = Store(Path(root))
        store.save_settings(dict(ai_enabled=False, autostart=False, schedule_enabled=False))
        now = now_iso()
        rows = [dict(id=f"select-{i}", title=f"Across the river {i}", source_name="Sample",
                     url=f"https://example.org/river/{i}", category="兴趣探索", summary=ENGLISH,
                     source_content=ENGLISH, content_scope="source_full_text",
                     fetched_at=now, published_at=now, **translation_fields(ENGLISH, CHINESE))
                for i in range(2)]
        store.put_items(rows)
        store.save_digest(dict(id="selection", title="选中朗读", item_ids=[r["id"] for r in rows],
                               created_at=now, status="ready", slot_key=""))
        self.window = MainWindow(store, Engine(store), auto_start=False)
        self.window._allow_system_changes = False
        self.addCleanup(self.cleanup_window)
        self.window.resize(1150, 840)
        self.window.show()
        self.app.processEvents()
        first = next(card.property("articleId") for n in range(self.window.feed_layout.count())
                     if (card := self.window.feed_layout.itemAt(n).widget()) and card.property("articleId"))
        self.window.open_article(first, load_summary=False)
        self.app.processEvents()
        self.reader = self.window._reader_dialog
        self.browser = self.reader.browser
        self.assertIn(CHINESE, self.browser.toPlainText())

    def cleanup_window(self):
        if self.app.activePopupWidget():
            self.app.activePopupWidget().close()
        if self.window.worker:
            self.window.worker.wait(4000)
            self.app.processEvents()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def select(self, text):
        start = self.browser.toPlainText().index(text)
        cursor = self.browser.textCursor()
        cursor.setPosition(start)
        left = self.browser.cursorRect(cursor).center()
        cursor.setPosition(start + len(text))
        right = self.browser.cursorRect(cursor).center()
        view = self.browser.viewport()
        self.assertTrue(view.rect().contains(left) and view.rect().contains(right))
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=left)
        QTest.mouseMove(view, right)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=right)
        self.app.processEvents()
        self.assertEqual(selected_text(self.browser), text)

    def popup(self):
        view = self.browser.viewport()
        pos = self.browser.cursorRect().center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, view.mapToGlobal(pos))
        with patch.object(self.window, "build_context_menu", wraps=self.window.build_context_menu) as build:
            self.app.sendEvent(view, event)
            build.assert_called_once_with(view, event.globalPos())
        self.app.processEvents()
        menu = self.app.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        self.assertEqual(menu.objectName(), "readerContextMenu")
        self.assertEqual([a.objectName() for a in menu.actions()[:2]], ["contextRefresh", "contextFetch"])
        return menu

    def click(self, button):
        self.assertTrue(button.isVisible() and button.isEnabled())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def click_menu_action(self, name, label):
        menu = self.popup()
        action = next(a for a in menu.actions() if a.objectName() == name)
        self.assertTrue(action.isEnabled())
        self.assertEqual(action.text(), label)
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        self.app.processEvents()

    def test_drag_copy_and_read_chinese_translation_until_stopped(self):
        self.assertTrue(self.reader.copy_button.isHidden())
        self.assertTrue(self.reader.speech_button.isHidden())
        self.select(CHINESE)
        self.click(self.reader.copy_button)
        self.clipboard.setText.assert_called_once_with(CHINESE)
        self.assertEqual(selected_text(self.browser), CHINESE)
        self.assertFalse(self.voices)
        self.click(self.reader.speech_button)
        self.assertEqual(self.voices[0].spoken, [("zh_CN", CHINESE)])
        self.assertIn("停止", self.reader.speech_button.text())
        self.browser.moveCursor(QTextCursor.MoveOperation.Start)
        self.assertTrue(self.reader.copy_button.isHidden())
        self.click(self.reader.speech_button)
        self.assertEqual(self.voices[0].stops, [SilentVoice.BoundaryHint.Immediate])
        self.assertTrue(self.reader.speech_button.isHidden())

    def test_filtered_right_click_has_native_copy_and_plays_only_selection(self):
        menu = self.popup()
        self.assertFalse(any(a.objectName() == "readerSpeakSelection" for a in menu.actions()))
        menu.close()
        selection = "the old bridge"
        self.select(selection)
        menu = self.popup()
        copy = next(a for a in menu.actions() if a.objectName() == "edit-copy"
                    or a.text().replace("&", "").split("\t")[0] in ("Copy", "复制"))
        self.assertTrue(copy.isEnabled())
        menu.close()
        self.click_menu_action("readerSpeakSelection", "朗读选中文字")
        self.assertEqual(self.voices[0].spoken, [("en_US", selection)])
        self.assertIn("停止", self.reader.speech_button.text())
        self.click_menu_action("readerSpeakSelection", "停止朗读")
        self.assertFalse(self.reader.speech.is_speaking())
        self.assertEqual(self.voices[0].stops, [SilentVoice.BoundaryHint.Immediate])
        self.clipboard.setText.assert_not_called()

    def check_selection_translation(self, provider, selection, result, language):
        self.store.save_settings({"ai_enabled": True, "ai_provider": provider, provider + "_model": "reader-test"})
        self.secret.return_value = "synthetic-key"
        self.model.side_effect = None
        output = json.dumps({"translation": result}, ensure_ascii=False)
        self.model.return_value = (
            {"status": "completed", "output": [{"content": [{"type": "output_text", "text": output}]}]}
            if provider == "openai" else {"choices": [{"finish_reason": "stop", "message": {"content": output}}]})
        before = self.browser.toPlainText()
        self.select(selection)
        self.assertTrue(self.reader.translate_button.isVisible())
        self.click_menu_action("readerTranslateSelection", "翻译选中文字")
        deadline = monotonic() + 5
        while self.window.busy and monotonic() < deadline:
            QTest.qWait(10)
        self.app.processEvents()
        self.assertFalse(self.window.busy)
        self.model.assert_called_once()
        _, payload, _, chosen = self.model.call_args.args
        self.assertEqual(chosen, provider)
        if provider == "openai":
            self.assertEqual(payload["input"], selection)
            self.assertIn(language, payload["instructions"])
        else:
            self.assertEqual(payload["messages"][-1]["content"], selection)
            self.assertIn(language, payload["messages"][0]["content"])
        self.assertTrue(self.reader.translation_panel.isVisible(), self.reader.summary_status.text())
        self.assertEqual(self.reader.translation_text.toPlainText(), result)
        self.assertEqual(self.browser.toPlainText(), before)
        self.assertEqual(self.store.get_item(self.reader.item_id)["ai_translation"], CHINESE)
        with patch.object(QApplication, "clipboard", return_value=self.clipboard):
            self.click(self.reader.copy_translation)
        self.clipboard.setText.assert_called_once_with(result)
        close = next(b for b in self.reader.translation_panel.findChildren(QPushButton) if b.text() == "收起")
        self.click(close)
        self.assertFalse(self.reader.translation_panel.isVisible())
        self.assertFalse(self.voices)

    def test_filtered_right_click_english_to_chinese_and_copy_translation(self):
        self.check_selection_translation("openai", "the old bridge", "那座老桥", "简体中文")

    def test_filtered_right_click_chinese_to_english_and_copy_translation(self):
        self.check_selection_translation("deepseek", "一只小鸟", "a little bird", "英文")

    def test_filtered_right_click_without_selection_scrolls_to_cached_translation(self):
        long_story = "\n".join(f"Day {i}. {ENGLISH}" for i in range(80))
        item = dict(self.store.get_item(self.reader.item_id), article_content=long_story)
        item.update(translation_fields(translation_source(item), CHINESE))
        self.assertTrue(self.reader.show_content(item))
        self.app.processEvents()
        bar = self.browser.verticalScrollBar()
        marker = self.browser.document().find("原文翻译")
        self.assertFalse(marker.isNull())
        self.assertGreater(self.browser.cursorRect(marker).top(), self.browser.viewport().height())
        self.assertEqual(bar.value(), 0)
        self.click_menu_action("readerTranslateOriginal", "查看原文翻译")
        self.assertGreater(bar.value(), 0)
        self.assertTrue(self.browser.viewport().rect().intersects(self.browser.cursorRect(marker)))
        self.assertFalse(self.reader.translation_panel.isVisible())
        self.model.assert_not_called()

    def test_next_article_stops_playback_and_does_not_carry_selection(self):
        self.select(ENGLISH)
        self.click(self.reader.speech_button)
        self.assertEqual(self.voices[0].spoken, [("en_US", ENGLISH)])
        item_id = self.reader.item_id
        self.click(self.reader.next_button)
        other = self.window._reader_dialog
        self.assertNotEqual(other.item_id, item_id)
        self.assertEqual(self.voices[0].stops, [SilentVoice.BoundaryHint.Immediate])
        self.assertTrue(other.copy_button.isHidden())
        self.assertTrue(other.speech_button.isHidden())
        self.assertFalse(other.speech.is_speaking())
        self.assertFalse(selected_text(other.browser))

    def test_back_to_list_stops_narration(self):
        self.select("The train")
        self.click(self.reader.speech_button)
        self.click(self.reader.back_button)
        self.assertIsNone(self.window._reader_dialog)
        self.assertEqual(self.voices[0].stops, [SilentVoice.BoundaryHint.Immediate])


if __name__ == "__main__":
    unittest.main()
