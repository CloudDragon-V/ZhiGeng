"""Drive the viewport overlay through hit testing, never a direct button click."""
import unittest

import test_inline_reading_v036 as fixture
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton


class FloatingCollapse(unittest.TestCase):
    setUp = fixture.InlineReading.setUp
    cleanup_window = fixture.InlineReading.cleanup_window
    settle = fixture.InlineReading.settle
    cards = fixture.InlineReading.cards
    card = fixture.InlineReading.card
    click = fixture.InlineReading.click
    expand = fixture.InlineReading.expand

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def overlay(self, *, visible=True):
        self.settle()
        controls = [b for b in self.window.findChildren(QPushButton, "inlineCollapse") if b.isVisible()]
        self.assertEqual(len(controls), int(visible))
        if visible:
            button, = controls
            view = self.scroll.viewport()
            self.assertIs(button.parentWidget(), view)
            self.assertTrue(button.isEnabled())
            box = button.geometry()
            self.assertTrue(view.rect().contains(box))
            self.assertLess(view.rect().right() - box.right(), 64)
            self.assertLess(view.rect().bottom() - box.bottom(), 64)
            self.assertIs(view.childAt(box.center()), button)
            return box

    def collapse(self):
        point = self.scroll.viewport().mapTo(self.window, self.overlay().center())
        QTest.mouseClick(self.window.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
        self.settle()

    def test_pinned_through_scrolling_resize_theme_and_zoom_then_returns_to_card(self):
        self.overlay(visible=False)
        target = self.cards()[6]
        bar = self.scroll.verticalScrollBar()
        bar.setValue(target.y() - 36)
        self.settle()
        top = target.y() - bar.value()
        opened = self.expand(target)
        iid = opened.item_id
        original = self.overlay()
        bar.setValue(opened.y() + opened.height() // 2)
        self.assertEqual(self.overlay(), original)
        self.window.resize(912, 720)
        self.window.set_reading_zoom(120)
        self.window.set_reading_theme("stars", remember=False)
        resized = self.overlay()
        self.assertNotEqual(resized.topLeft(), original.topLeft())
        bar.setValue(opened.y() + opened.height() - self.scroll.viewport().height())
        self.assertEqual(self.overlay(), resized)
        self.collapse()
        self.assertFalse(self.card(iid).property("inlineExpanded"))
        self.assertAlmostEqual(self.card(iid).y() - bar.value(), top, delta=3)
        self.overlay(visible=False)

    def test_largest_visible_article_wins_over_last_opened_one(self):
        first = self.expand(self.cards()[0])
        before = first.item_id
        bar = self.scroll.verticalScrollBar()
        bar.setValue(self.cards()[1].y() - 24)
        second = self.expand(self.cards()[1])
        # Scroll back across the boundary until roughly 70% of the view is article one.
        view = self.scroll.viewport()
        bar.setValue(second.y() - 7 * view.height() // 10)
        self.settle()
        boundary = second.y() - bar.value()
        self.assertGreater(boundary, view.height() // 2)
        self.assertLess(boundary, view.height())
        self.collapse()
        self.assertFalse(self.card(before).property("inlineExpanded"))
        self.assertTrue(self.card(second.item_id).property("inlineExpanded"))
        self.collapse()
        self.overlay(visible=False)

    def test_wheel_over_button_and_selection_near_the_bottom_edge(self):
        card = self.expand(self.cards()[0])
        viewport = self.scroll.viewport()
        bar = self.scroll.verticalScrollBar()
        bar.setValue(card.height() // 3)
        before = bar.value()
        button = self.overlay()
        QTest.wheelEvent(self.window.windowHandle(), viewport.mapTo(self.window, button.center()), QPoint(0, -120))
        self.assertEqual(self.overlay(), button)
        self.assertGreater(bar.value(), before)
        text = card.browser.viewport()
        end = text.mapFrom(viewport, QPoint(button.center().x(), viewport.height() - 6))
        start = end - QPoint(240, 112)
        QTest.mousePress(text, fixture.LEFT, pos=start)
        QTest.mouseMove(text, end)
        QTest.mouseRelease(text, fixture.LEFT, pos=end)
        self.settle()
        tools = card.selection_toolbar
        self.assertTrue(tools.isVisible())
        box = tools.geometry().translated(text.mapTo(viewport, QPoint()))
        self.assertTrue(viewport.rect().contains(box))
        self.assertFalse(button.intersects(box))
        self.collapse()
        self.overlay(visible=False)

    def test_feed_and_saved_have_independent_targets_and_drop_deleted_cards(self):
        iid = self.expand(self.cards()[0]).item_id
        self.overlay()
        self.window.navigate(1)
        self.scroll, self.layout = self.window.saved_scroll, self.window.saved_layout
        self.overlay(visible=False)
        saved = self.expand(self.card(iid))
        self.scroll.verticalScrollBar().setValue(saved.y() + saved.height() // 2)
        self.window.render_saved()
        self.collapse()
        self.assertFalse(self.card(iid).property("inlineExpanded"))
        self.overlay(visible=False)
        self.window.navigate(2)
        self.overlay(visible=False)
        self.window.navigate(0)
        self.scroll, self.layout = self.window.feed_scroll, self.window.feed_layout
        self.window.render_feed()
        self.overlay()
        self.assertTrue(self.card(iid).property("inlineExpanded"))
        self.window.delete_article(iid)
        self.overlay(visible=False)
        self.assertNotIn(iid, [c.property("articleId") for c in self.cards()])
        self.window.undo_last_delete()
        self.overlay(visible=False)
        self.assertFalse(self.card(iid).property("inlineExpanded"))


if __name__ == "__main__":
    unittest.main()
