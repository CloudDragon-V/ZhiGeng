"""Qt mouse/keyboard selection geometry, inline clipping and title translation."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QContextMenuEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QScrollArea, QTextBrowser
from test_reader_speech_v034 import SilentVoice
from test_reader_wheel_v020 import wheel
from zhigeng.reader_speech import selected_text
from zhigeng.reader_view import ArticleReaderDialog, _populate_document
from zhigeng.reading_policy import translation_fields, translation_source
from zhigeng.reading_theme import apply_theme_tree, palette
from zhigeng.selection_toolbar import SelectionToolbar

TEXT = ("We had been waiting for the train all afternoon.\n"
        "When it finally arrived, nobody stepped onto the platform.\n"
        "There were wildflowers growing in the spaces between the seats.")
ZH = "我们等了整整一个下午。\n列车终于进站，站台上却没走下来一个乘客。\n座椅缝隙里开着野花。"
ITEM = dict(id="train", title="An Unexpected Train", summary=TEXT, source_name="英文小说",
            content_scope="source_summary", **translation_fields(TEXT, ZH))
LEFT = Qt.MouseButton.LeftButton


class SelectionToolbarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.clipboard = self.enterContext(patch("zhigeng.reader_speech.QApplication")).clipboard.return_value
        self.enterContext(patch("zhigeng.reader_speech._system_engine", side_effect=SilentVoice))
        self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("no model calls")))
        self.reader = ArticleReaderDialog(ITEM, lambda _: None)
        self.addCleanup(self.dispose, self.reader)
        self.reader.resize(760, 570)
        self.reader.show()
        self.app.processEvents()
        self.browser = self.reader.browser
        self.bar = self.reader.selection_toolbar

    def dispose(self, widget):
        if self.app.activePopupWidget():
            self.app.activePopupWidget().close()
        widget.hide()
        widget.deleteLater()
        QCoreApplication.sendPostedEvents(widget, QEvent.Type.DeferredDelete)

    def drag(self, view, bar, start, end):
        QTest.mousePress(view, LEFT, pos=start)
        QTest.mouseMove(view, end)
        self.app.processEvents()
        self.assertFalse(bar.isVisible(), "must not cover the selection while dragging")
        QTest.mouseRelease(view, LEFT, pos=end)
        self.app.processEvents()
        self.assertTrue(bar.isVisible())
        self.assertTrue(view.visibleRegion().boundingRect().contains(bar.geometry()))
        self.assertFalse(bar.geometry().contains(end))

    def select(self, text, reverse=False):
        c = self.browser.document().find(text)
        self.assertFalse(c.isNull())
        end = self.browser.cursorRect(c).center()
        c.setPosition(c.selectionStart())
        start = self.browser.cursorRect(c).center()
        if reverse:
            start, end = end, start
        self.drag(self.browser.viewport(), self.bar, start, end)
        self.assertEqual(selected_text(self.browser), text)
        return end

    def test_toolbar_opens_at_release_then_stays_put_for_copy_and_translation(self):
        before = self.browser.geometry()
        anchor = self.select("nobody stepped")
        self.assertLess(self.bar.geometry().bottom(), anchor.y())
        self.assertLessEqual(abs(self.bar.geometry().center().x() - anchor.x()), 2)
        self.assertEqual(self.browser.geometry(), before)
        box = self.bar.geometry()
        QTest.mouseMove(self.browser.viewport(), QPoint(28, 180))
        QTest.mouseMove(self.bar.copy_button, self.bar.copy_button.rect().center())
        self.assertEqual(self.bar.geometry(), box)
        QTest.mouseClick(self.reader.copy_button, LEFT)
        self.clipboard.setText.assert_called_once_with("nobody stepped")
        self.assertEqual(self.bar.geometry(), box)
        values = []
        self.reader.translation_requested.connect(values.append)
        QTest.mouseClick(self.reader.translate_button, LEFT)
        self.assertEqual(values, ["nobody stepped"])
        self.assertFalse(self.bar.isVisible())

    def test_top_left_flips_below_and_right_edge_clamps_in_every_theme(self):
        for theme in ("desk", "stars", "sky", "plain"):
            with self.subTest(theme=theme):
                apply_theme_tree(self.reader, theme)
                self.app.processEvents()
                anchor = self.select("We had", reverse=True)
                self.assertGreater(self.bar.y(), anchor.y())
                self.assertIn(palette(theme)["ink"], self.bar.styleSheet())
                view = self.browser.viewport()
                self.drag(view, self.bar, QPoint(100, anchor.y()), QPoint(view.width() - 4, anchor.y()))
                self.assertGreater(self.bar.geometry().right(), view.width() - 14)
                self.browser.moveCursor(QTextCursor.MoveOperation.Start)
                self.assertTrue(self.bar.isHidden())

    def test_keyboard_find_outside_click_wheel_and_scrollbar(self):
        self.browser.setPlainText("\n".join(f"{i}. {TEXT}" for i in range(60)))
        self.assertTrue(self.browser.find("train"))
        self.assertTrue(self.reader.copy_button.isVisible())
        QTest.mouseClick(self.reader.meta_label, LEFT)
        self.assertTrue(self.bar.isHidden())
        self.browser.setFocus()
        QTest.keyClick(self.browser, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(self.bar.isVisible())
        wheel(self.browser.viewport(), -120)
        self.assertTrue(self.bar.isHidden())
        self.browser.moveCursor(QTextCursor.MoveOperation.Start)
        self.assertTrue(self.browser.find("wildflowers"))
        self.browser.verticalScrollBar().setValue(180)
        self.assertTrue(self.bar.isHidden())
        self.reader.hide()
        self.reader.show()
        self.app.processEvents()
        self.assertTrue(self.bar.isHidden())

    def test_narration_keeps_a_compact_stop_on_dismissal(self):
        self.select("nobody stepped")
        QTest.mouseClick(self.reader.speech_button, LEFT)
        self.app.processEvents()
        self.assertTrue(self.reader.speech.is_speaking())
        wheel(self.browser.viewport(), -120)
        self.app.processEvents()
        self.assertFalse(self.reader.translate_button.isVisible())
        self.assertFalse(self.reader.copy_button.isVisible())
        self.assertTrue(self.reader.speech_button.isVisible())
        self.assertIn("停止", self.reader.speech_button.text())
        self.assertTrue(self.browser.viewport().rect().contains(self.bar.geometry()))
        QTest.mouseClick(self.reader.speech_button, LEFT)
        self.assertFalse(self.reader.speech.is_speaking())
        self.assertTrue(self.bar.isHidden())

    def test_inline_editor_respects_outer_scroll_area_and_closes_on_scroll(self):
        host = QScrollArea()
        self.addCleanup(self.dispose, host)
        host.resize(280, 205)
        inline = QTextBrowser()
        inline.resize(240, 1550)
        inline.setPlainText("\n".join(f"Train {i}. Looking out the window." for i in range(65)))
        bar = SelectionToolbar(inline)
        host.setWidget(inline)
        host.show()
        host.verticalScrollBar().setValue(630)
        self.app.processEvents()
        view = inline.viewport()
        visible = view.visibleRegion().boundingRect()
        self.assertGreater(visible.top(), 500)
        y = visible.top() + 20
        self.drag(view, bar, QPoint(18, y), QPoint(174, y))
        self.assertTrue(visible.contains(bar.geometry()))
        self.assertGreater(bar.y(), y)
        host.verticalScrollBar().setValue(690)
        self.app.processEvents()
        self.assertTrue(bar.isHidden())
        bar.speak_or_stop()
        self.app.processEvents()
        self.assertTrue(bar.speech_button.isVisible())
        inline.move(0, -1750)
        self.app.processEvents()
        self.assertTrue(bar.isHidden())
        inline.move(0, -690)
        self.app.processEvents()
        self.assertTrue(bar.speech_button.isVisible())
        self.assertTrue(view.visibleRegion().boundingRect().contains(bar.geometry()))
        host.hide()
        self.assertFalse(bar.speech.is_speaking())

    def test_inline_expansion_has_no_duplicate_fold_and_keeps_translation_link(self):
        self.assertEqual(self.browser.toPlainText(), TEXT + "\n原文翻译\n" + ZH)
        _populate_document(self.browser, dict(ITEM, source_content_trimmed=True), inline=True)
        self.assertTrue(self.browser.toPlainText().startswith("英文摘录\n"))
        short = dict(ITEM, article_content=TEXT, source_text_truncated=True)
        _populate_document(self.browser, short, inline=True)
        self.assertTrue(self.browser.toPlainText().startswith("英文摘录\n"))
        short.update(article_content_scope="source_full_text", ai_summary="旧摘要不应挤占短文。")
        _populate_document(self.browser, short, inline=True)
        self.assertEqual(self.browser.toPlainText(), TEXT + "\n原文翻译\n" + ZH)
        long = "\n".join(f"Day {i}. {TEXT}" for i in range(44))
        row = dict(ITEM, source_content=long, ai_summary="车站里发生了一件出乎意料的事。")
        _populate_document(self.browser, row, include_source=True, inline=True)
        plain = self.browser.toPlainText()
        self.assertIn(long, plain)
        self.assertNotIn("收起全文", plain)
        self.assertNotIn("展开全文", plain)
        c = self.browser.document().find("翻译全文")
        self.assertEqual(c.charFormat().anchorHref(), "reader:translate")
        row.update(translation_fields(translation_source(row), ZH))
        _populate_document(self.browser, row, include_source=True, inline=True)
        self.assertIn(ZH, self.browser.toPlainText())

    def test_title_context_translates_once_and_long_result_collapses(self):
        calls = []
        self.reader.title_translation_requested.connect(lambda: calls.append(True))

        def title_action(label):
            target = self.reader.title_label
            point = target.rect().center()
            event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, target.mapToGlobal(point))
            self.app.sendEvent(target, event)
            menu = self.app.activePopupWidget()
            self.assertIsInstance(menu, QMenu)
            action = next(a for a in menu.actions() if a.objectName() == "readerTranslateTitle")
            self.assertEqual(action.text(), label)
            QTest.mouseClick(menu, LEFT, pos=menu.actionGeometry(action).center())
            self.app.processEvents()

        title_action("翻译标题")
        self.assertEqual(calls, [True])
        panel = self.reader.title_translation_panel
        self.reader.show_title_translation("一列意想不到的火车。 " * 120)
        self.app.processEvents()
        self.assertTrue(panel.isVisible())
        self.assertLessEqual(panel.height(), self.reader.height() // 7)
        self.assertGreater(self.reader.title_translation_text.verticalScrollBar().maximum(), 0)
        self.assertLess(self.reader.title_label.geometry().bottom(), panel.y())
        self.assertLess(panel.geometry().bottom(), self.reader.meta_label.y())
        QTest.mouseClick(panel.findChild(QPushButton), LEFT)
        self.assertFalse(panel.isVisible())
        title_action("查看标题翻译")
        self.assertTrue(panel.isVisible())
        self.assertEqual(calls, [True])


if __name__ == "__main__":
    unittest.main()
