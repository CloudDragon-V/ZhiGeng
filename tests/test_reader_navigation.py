"""Reading queue controls, narrow layout and late-content viewport preservation."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from zhigeng.reader_view import ArticleReaderDialog


class ReaderNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.item = {
            "id": "second", "title": "AI 应用进步很快，你该跟进到哪一层？",
            "source_name": "测试来源", "url": "https://example.org/story",
            "summary": "读到的信息，需要在练习中形成自己的判断。",
            "article_content": "\n".join(f"段落 {i:03d}：这里是每段不同的阅读材料。" + "正文和摘要都需要保持可读，更新到达时仍应留在正在读的段落。" * 3 for i in range(90)),
        }
        self.reader = ArticleReaderDialog(self.item, Mock(), embedded=True)
        self.reader.resize(760, 720)
        self.reader.show()
        self.app.processEvents()

    def tearDown(self):
        if popup := self.app.activePopupWidget():
            popup.close()
        self.reader.close()
        self.reader.deleteLater()
        self.app.processEvents()

    def test_queue_refresh_is_silent_and_selection_emits_actual_id(self):
        selected = Mock()
        self.reader.article_requested.connect(selected)
        rows = [{"id": "first", "title": "第一篇"}, self.item, {"id": "last", "title": "末篇"}, self.item]
        self.reader.set_article_index(rows, "second")
        selected.assert_not_called()
        self.assertEqual(self.reader.article_index.count(), 3)
        self.assertEqual(self.reader.article_index.currentData(), "second")
        self.reader.article_index.activated.emit(1)
        selected.assert_not_called()
        self.reader.article_index.activated.emit(2)
        selected.assert_called_once_with("last")

    def test_previous_next_respect_queue_boundaries(self):
        previous, following = Mock(), Mock()
        self.reader.previous_requested.connect(previous)
        self.reader.next_requested.connect(following)
        self.reader.set_navigation("第一篇", "末篇", 2, 3)
        self.reader.previous_button.click()
        self.reader.next_button.click()
        previous.assert_called_once()
        following.assert_called_once()
        self.assertEqual(self.reader.position_label.text(), "2 / 3")
        self.reader.set_navigation("", "第二篇", 1, 3)
        self.reader.previous_button.click()
        self.assertEqual(previous.call_count, 1)
        self.reader.set_navigation("第二篇", "", 3, 3)
        self.assertFalse(self.reader.next_button.isEnabled())

    def context_menu(self, widget, point=QPoint(12, 12)):
        # A native right click delivers this same context-menu event to Qt.
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, widget.mapToGlobal(point))
        self.app.sendEvent(widget, event)
        self.app.processEvents()
        menu = self.app.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        self.assertEqual(menu.objectName(), "readerContextMenu")
        return menu

    def click_menu(self, menu, name):
        action = next(action for action in menu.actions() if action.objectName() == name)
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        self.app.processEvents()

    def test_body_context_menu_navigates_and_preserves_native_copy(self):
        following = Mock()
        self.reader.next_requested.connect(following)
        self.reader.set_navigation("第一篇", "末篇", 2, 3)
        self.reader.browser.selectAll()
        selected_text = self.reader.browser.textCursor().selectedText()
        menu = self.context_menu(self.reader.browser.viewport())
        self.assertEqual(menu.actions()[0].objectName(), "contextRefresh")
        self.assertEqual(menu.actions()[0].text(), "刷新排序")
        navigation = [a.text() for a in menu.actions() if a.objectName() in
                      ("readerContextBack", "readerContextPrevious", "readerContextNext")]
        self.assertEqual(navigation, ["返回列表", "上一篇", "下一篇"])
        copy = next(a for a in menu.actions() if a.objectName() == "edit-copy")
        self.assertTrue(copy.isEnabled())
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(copy).center())
        self.app.processEvents()
        self.assertEqual(self.app.clipboard().text(), selected_text.replace("\u2029", "\n"))
        following.assert_not_called()
        self.click_menu(self.context_menu(self.reader.browser.viewport()), "readerContextNext")
        following.assert_called_once()

    def test_blank_paper_context_menu_returns_and_navigation_respects_boundaries(self):
        returned, previous, following = Mock(), Mock(), Mock()
        self.reader.finished.connect(returned)
        self.reader.previous_requested.connect(previous)
        self.reader.next_requested.connect(following)
        self.reader.set_navigation("", "第二篇", 1, 3)
        menu = self.context_menu(self.reader.paper, QPoint(2, 2))
        actions = {a.objectName(): a for a in menu.actions()}
        self.assertFalse(actions["readerContextPrevious"].isEnabled())
        self.assertTrue(actions["readerContextNext"].isEnabled())
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(actions["readerContextPrevious"]).center())
        self.app.processEvents()
        previous.assert_not_called()
        menu.close()
        self.reader.set_navigation("第二篇", "", 3, 3)
        menu = self.context_menu(self.reader, QPoint(2, 2))
        actions = {a.objectName(): a for a in menu.actions()}
        self.assertFalse(actions["readerContextNext"].isEnabled())
        self.click_menu(menu, "readerContextPrevious")
        previous.assert_called_once()
        following.assert_not_called()
        self.click_menu(self.context_menu(self.reader.paper, QPoint(2, 2)), "readerContextBack")
        returned.assert_called_once_with(self.reader.DialogCode.Accepted)

    def test_narrow_reader_keeps_controls_and_body_inside_width(self):
        self.reader.set_article_index([self.item, {"id": "long", "title": "一个特别长的目录标题" * 40}], self.item["id"])
        self.reader.resize(430, 720)
        self.assertFalse(self.reader.article_index.isVisible())
        self.reader.directory_button.click()
        self.app.processEvents()
        self.assertTrue(self.reader.article_index.isVisible())
        self.assertEqual(self.reader.width(), 430)
        self.assertTrue(self.reader._compact)
        self.assertEqual(self.reader.title_label.font().pixelSize(), 25)
        self.assertGreater(self.reader.browser.height(), 90)
        for widget in [self.reader.article_index, self.reader.previous_button, self.reader.next_button, *self.reader._action_buttons]:
            point = widget.mapTo(self.reader, QPoint())
            self.assertGreaterEqual(point.x(), 0)
            self.assertLessEqual(point.x() + widget.width(), self.reader.width())
        self.assertFalse(self.reader.browser.horizontalScrollBar().isVisible())

    def test_body_baseline_spacing_is_readable_at_both_widths(self):
        self.reader.source_button.click()
        self.app.processEvents()
        for width in (430, 760):
            self.reader.resize(width, 720)
            self.app.processEvents()
            document = self.reader.browser.document()
            document.documentLayout().documentSize()
            block = document.find("段落 045").block()
            layout = block.layout()
            self.assertGreater(layout.lineCount(), 1)
            distance = layout.lineAt(1).y() - layout.lineAt(0).y()
            self.assertGreaterEqual(distance, 33)
            self.assertLessEqual(distance, 35)
            self.assertEqual(self.reader.title_label.font().pixelSize(), 25 if width < 550 else 29)

    def test_content_arriving_above_body_preserves_visible_passage(self):
        self.reader.source_button.click()
        self.app.processEvents()
        cursor = self.reader.browser.document().find("段落 045")
        self.assertFalse(cursor.isNull())
        self.reader.browser.setTextCursor(cursor)
        self.reader.browser.ensureCursorVisible()
        self.reader.browser.verticalScrollBar().setValue(self.reader.browser.verticalScrollBar().value() + 13)
        self.app.processEvents()
        before = self.reader._capture_text_position()
        self.assertIsNotNone(before)
        updated = dict(self.item, ai_summary="新的较长摘要。" * 30, ai_appraisal="新到达的独立评议。" * 35)
        self.reader.show_content(updated)
        self.app.processEvents()
        after = self.reader._capture_text_position()
        self.assertEqual(after[:3], before[:3])
        self.assertLessEqual(abs(after[3] - before[3]), 2)
        self.assertNotIn(updated["ai_appraisal"], self.reader.browser.toPlainText())
        self.reader.set_comments_expanded(True)
        self.assertIn(updated["ai_appraisal"], self.reader.comments_panel.browser.toPlainText())

    def test_more_menu_keeps_original_and_feedback_actions(self):
        original, feedback = Mock(), Mock()
        self.reader.original_requested.connect(original)
        self.reader.feedback_requested.connect(feedback)
        actions = self.reader.more_button.menu().actions()
        next(action for action in actions if "原文" in action.text()).trigger()
        original.assert_called_once()
        menu = next(action.menu() for action in actions if action.menu())
        next(action for action in menu.actions() if action.text() == "少推此类").trigger()
        feedback.assert_called_once_with("less")


if __name__ == "__main__":
    unittest.main()
