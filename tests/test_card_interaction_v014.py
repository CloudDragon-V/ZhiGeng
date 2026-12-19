"""Real Qt mouse gestures on built newspaper cards and their child controls."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest
from unittest.mock import Mock

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton

from zhigeng.card_interaction import ClickableBriefFrame
from zhigeng.compact_card import CompactBriefCard
from zhigeng.paper_theme import TypesetLabel
from zhigeng.ui import MainWindow


class CardInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = Mock()
        self.item = {"id": "wide-click", "title": "文明的历史是小麦的历史",
                     "summary": "小麦进入早期城市的粮食储存和税收记录，文字承担起资源管理的功能。" * 3,
                     "ai_appraisal": "粮食储存需要核算数量和归属，行政记录由此成为组织城市生活的一种工具。",
                     "source_name": "本地验收材料", "category": "兴趣探索",
                     "published_at": "2026-11-30T08:00:00+08:00", "url": "https://example.com/article"}
        self.card = MainWindow.article_card(self.owner, self.item, lead=True)
        self.card.resize(820, 650)
        self.card.show()
        self.settle()

    def tearDown(self):
        self.card.close()
        self.card.deleteLater()
        self.settle()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(10)
        self.app.processEvents()

    def click(self, widget, position=None, button=Qt.MouseButton.LeftButton):
        QTest.mouseClick(widget, button, Qt.KeyboardModifier.NoModifier,
                         position if position is not None else widget.rect().center())
        self.settle()

    def test_every_text_and_nested_opinion_region_opens_exactly_once(self):
        widgets = [self.card.findChild(QLabel, name) for name in
                   ("articleSection", "leadHeadline", "byline", "opinionHeading")]
        widgets += self.card.findChildren(TypesetLabel)
        widgets.append(self.card.findChild(QLabel, "opinionHeading").parentWidget())
        for widget in widgets:
            with self.subTest(widget=widget.objectName(), cls=type(widget).__name__):
                self.owner.open_article.reset_mock()
                self.click(widget, QPoint(2, 2) if widget.objectName() == "articleOpinion" else None)
                self.owner.open_article.assert_called_once_with("wide-click")

    def test_card_whitespace_opens_once_and_keyboard_also_works(self):
        self.click(self.card, QPoint(4, 4))
        self.owner.open_article.assert_called_once_with("wide-click")
        self.owner.open_article.reset_mock()
        self.card.setFocus()
        QTest.keyClick(self.card, Qt.Key.Key_Return)
        self.owner.open_article.assert_called_once_with("wide-click")

    def test_child_buttons_keep_their_own_actions(self):
        actions = {"收藏": "toggle_saved", "各界评论": "open_commentary", "与 AI 聊聊": "open_discussion"}
        for text, callback in actions.items():
            with self.subTest(button=text):
                widget = next(b for b in self.card.findChildren(QPushButton) if b.text() == text)
                self.click(widget)
                getattr(self.owner, callback).assert_called_once_with("wide-click")
                self.owner.open_article.assert_not_called()
        reader = next(b for b in self.card.findChildren(QPushButton) if b.text() == "展开阅读")
        self.click(reader)
        self.owner.open_article.assert_called_once_with("wide-click")

    def test_more_menu_remains_a_menu(self):
        more = next(b for b in self.card.findChildren(QPushButton) if b.text() == "更多")
        observed = []
        def dismiss():
            observed.append(more.menu().isVisible())
            more.menu().close()
        QTimer.singleShot(40, dismiss)
        self.click(more)
        QTest.qWait(60)
        self.assertEqual(observed, [True])
        self.owner.open_article.assert_not_called()

    def test_drag_selects_text_without_entering_reader(self):
        for widget in (self.card.findChild(QLabel, "leadHeadline"), *self.card.findChildren(TypesetLabel)):
            with self.subTest(widget=widget.text()[:15]):
                y = 9 if isinstance(widget, TypesetLabel) else widget.rect().center().y()
                start, end = QPoint(3, y), QPoint(110, y)
                QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
                QTest.mouseMove(widget, end, 15)
                QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=end)
                self.settle()
                self.assertTrue(widget.hasSelectedText())
                self.owner.open_article.assert_not_called()

    def test_drag_away_and_back_does_not_become_click(self):
        QTest.mousePress(self.card, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        QTest.mouseMove(self.card, QPoint(80, 4), 15)
        QTest.mouseMove(self.card, QPoint(4, 4), 15)
        QTest.mouseRelease(self.card, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        self.owner.open_article.assert_not_called()

    def test_release_outside_or_without_press_does_not_open(self):
        QTest.mouseRelease(self.card, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        QTest.mousePress(self.card, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        QTest.mouseRelease(self.card, Qt.MouseButton.LeftButton, pos=QPoint(-1, 4))
        self.owner.open_article.assert_not_called()

    def test_right_click_does_not_enter_reader(self):
        self.click(self.card, QPoint(4, 4), Qt.MouseButton.RightButton)
        self.owner.open_article.assert_not_called()

    def test_wheel_cancels_pending_click(self):
        point = QPoint(4, 4)
        QTest.mousePress(self.card, Qt.MouseButton.LeftButton, pos=point)
        event = QWheelEvent(QPointF(point), QPointF(self.card.mapToGlobal(point)), QPoint(), QPoint(0, -120),
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        self.app.sendEvent(self.card, event)
        QTest.mouseRelease(self.card, Qt.MouseButton.LeftButton, pos=point)
        self.owner.open_article.assert_not_called()

    def test_link_activates_without_opening_card(self):
        link = QLabel('<a href="https://example.com/source">原文链接</a>', self.card)
        link.setGeometry(10, 5, 110, 25)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        link.show()
        self.card.enable_card_clicks()
        activated = Mock()
        link.linkActivated.connect(activated)
        self.click(link, QPoint(15, 10))
        activated.assert_called_once_with("https://example.com/source")
        self.owner.open_article.assert_not_called()

    def test_compact_card_uses_same_click_and_drag_rules(self):
        opened = Mock()
        compact = CompactBriefCard(self.item, opened, lambda value: "今天")
        compact.resize(800, 85)
        compact.show()
        try:
            self.settle()
            self.click(compact, QPoint(30, 50))
            opened.assert_called_once_with()
            opened.reset_mock()
            QTest.mousePress(compact, Qt.MouseButton.LeftButton, pos=QPoint(30, 50))
            QTest.mouseMove(compact, QPoint(100, 50), 15)
            QTest.mouseRelease(compact, Qt.MouseButton.LeftButton, pos=QPoint(100, 50))
            opened.assert_not_called()
            self.click(compact.read_button)
            opened.assert_called_once_with()
            opened.reset_mock()
            self.click(compact.more_button)
            opened.assert_not_called()
        finally:
            compact.close()
            compact.deleteLater()
            self.settle()


if __name__ == "__main__":
    unittest.main()
