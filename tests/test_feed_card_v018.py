"""Compact reading rows: useful controls, readable geometry and inline links."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from unittest import TestCase
from unittest.mock import Mock

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from zhigeng.compact_card import CompactBriefCard


class FeedCardTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.opened = Mock()
        self.actions = {key: Mock() for key in ("like", "dislike", "comments", "save", "share", "chat")}
        self.item = {"id": "fixture", "title": "一次具体变化：阅读界面的标题和摘要", "author": "示例作者", "source_name": "测试来源", "summary": "公开材料说明了这次变化的主要内容，包括适用范围、时间安排与读者接下来能够观察到的变化。" * 4}
        self.card = CompactBriefCard(self.item, self.opened, lambda _: "今天", self.actions)
        self.card.resize(622, 144)
        self.card.show()
        self.app.processEvents()

    def tearDown(self):
        self.card.hide()
        self.card.deleteLater()
        self.app.processEvents()

    def test_each_inline_action_calls_its_own_callback_without_opening_article(self):
        for key, button in (("like", self.card.like_button), ("dislike", self.card.dislike_button), ("comments", self.card.comment_button), ("save", self.card.save_button), ("share", self.card.share_button)):
            with self.subTest(key=key):
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                self.actions[key].assert_called_once_with()
                self.opened.assert_not_called()
        QTest.mouseClick(self.card.read_button, Qt.MouseButton.LeftButton)
        self.opened.assert_called_once_with()

    def test_card_click_keyboard_and_drag_remain_separate(self):
        QTest.mouseClick(self.card, Qt.MouseButton.LeftButton, pos=QPoint(30, 20))
        self.opened.assert_called_once_with()
        self.opened.reset_mock()
        QTest.mousePress(self.card, Qt.MouseButton.LeftButton, pos=QPoint(30, 50))
        QTest.mouseMove(self.card, QPoint(130, 50), 15)
        QTest.mouseRelease(self.card, Qt.MouseButton.LeftButton, pos=QPoint(130, 50))
        self.opened.assert_not_called()
        self.card.setFocus()
        QTest.keyClick(self.card, Qt.Key.Key_Return)
        self.opened.assert_called_once_with()

    def test_density_zoom_and_inline_link_geometry(self):
        for width in (280, 320, 622, 1000):
            for height in (85, 105, 130, 144, 168):
                previous = None
                for zoom in (70, 100, 130):
                    with self.subTest(width=width, height=height, zoom=zoom):
                        self.card.resize(width, height)
                        self.card.configure(height, zoom)
                        self.app.processEvents()
                        self.assertLessEqual(self.card.content_height, self.card.height())
                        self.assertGreaterEqual(self.card.title_size, 12)
                        self.assertLess(self.card.read_button.geometry().bottom(), self.card.actions_y)
                        self.assertGreaterEqual(self.card.read_button.x(), self.card.left)
                        self.assertLessEqual(self.card.read_button.geometry().right(), self.card.width() - self.card.left)
                        controls = [self.card.like_button, self.card.dislike_button, self.card.comment_button, self.card.save_button, self.card.share_button, self.card.more_button]
                        for before, after in zip(controls, controls[1:]):
                            if before.isVisible() and after.isVisible():
                                self.assertLess(before.geometry().right(), after.geometry().left())
                        if previous:
                            self.assertGreaterEqual(self.card.title_size, previous[0])
                            self.assertGreaterEqual(self.card.summary_size, previous[1])
                        previous = (self.card.title_size, self.card.summary_size)

    def test_short_excerpt_never_underlaps_the_reader_link(self):
        from PySide6.QtGui import QFontMetrics
        for length in range(1, 60):
            self.card.summary = "文" * length
            self.card.resize(320, 144)
            self.card.configure(144, 100)
            self.app.processEvents()
            last = self.card.excerpt_lines[-1]
            last_end = self.card.left + QFontMetrics(self.card.summary_font).horizontalAdvance(last)
            self.assertLessEqual(last_end, self.card.read_button.x())

    def test_known_author_and_real_flags_without_fabricated_counters(self):
        self.assertEqual(self.card.author, "示例作者")
        self.assertTrue(self.card.excerpt_lines[0].startswith("示例作者："))
        self.assertEqual(self.card.like_button.text(), "▲ 赞同")
        self.assertEqual(self.card.comment_button.text(), "评论 0")
        self.assertEqual(self.card.save_button.text(), "收藏")
        self.assertFalse(self.card.like_button.property("selected"))
        self.assertEqual(self.card.property("articleId"), "fixture")

    def test_long_title_wraps_when_room_exists_and_short_rows_elide(self):
        self.card.title = "长标题说明这次政策调整的主要内容、时间安排和不同人群受到的具体影响"
        self.card.resize(320, 144)
        self.card.configure(144, 100)
        self.app.processEvents()
        self.assertEqual(self.card.title_lines, 2)
        self.assertIn(self.card.summary_lines, (1, 2))
        self.assertEqual(len(self.card.title_display_lines), 2)
        self.assertLessEqual(self.card.content_height, self.card.height())
        self.card.configure(85, 100)
        self.assertEqual(self.card.title_lines, 1)
        self.assertTrue(self.card.title_display_lines[-1].endswith("…"))

    def test_normal_focus_has_no_selection_frame_but_keyboard_focus_does(self):
        self.card.clearFocus()
        self.card.setFocus(Qt.FocusReason.MouseFocusReason)
        self.app.processEvents()
        self.assertFalse(self.card._keyboard_focus)
        self.card.clearFocus()
        self.card.setFocus(Qt.FocusReason.TabFocusReason)
        self.app.processEvents()
        self.assertTrue(self.card._keyboard_focus)

    def test_saved_and_feedback_state_use_real_store_values(self):
        for value, expected in (("useful", (True, False)), ("less", (False, True)), ("", (False, False))):
            card = CompactBriefCard(dict(self.item, feedback=value, saved=True), self.opened, lambda _: "今天", self.actions)
            try:
                self.assertEqual((card.like_button.property("selected"), card.dislike_button.property("selected")), expected)
                self.assertEqual(card.save_button.text(), "已收藏")
            finally:
                card.deleteLater()
        self.app.processEvents()
