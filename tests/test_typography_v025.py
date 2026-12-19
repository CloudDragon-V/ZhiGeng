"""Bundled WenKai face, compact density, and theme rendering on real widgets."""
import json
import os
import sys
from pathlib import Path
import unittest
from PySide6.QtGui import QFontInfo, QFontDatabase
from PySide6.QtWidgets import QApplication
from zhigeng.paper_theme import READING_FAMILY, TypesetLabel
import test_inline_comments_ui_v022 as fixtures


class TypographyV025Tests(unittest.TestCase):
    setUp = fixtures.InlineCommentTests.setUp
    tearDown = fixtures.InlineCommentTests.tearDown
    cards = fixtures.InlineCommentTests.cards
    settle = fixtures.InlineCommentTests.settle
    wait_for = fixtures.InlineCommentTests.wait_for
    replace_fixture = fixtures.InlineCommentTests.replace_fixture

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls._qa_sans_font = -1
        if sys.platform == 'win32' and cls.app.platformName() == 'offscreen' and 'Microsoft YaHei UI' not in QFontDatabase.families():
            # Windows' offscreen plugin starts with an empty system font DB.
            # Use the same installed sans face as native Windows for this QA.
            font_path = Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'Fonts' / 'msyh.ttc'
            cls._qa_sans_font = QFontDatabase.addApplicationFont(str(font_path))
            if cls._qa_sans_font < 0:
                raise RuntimeError('字体 QA 无法加载 Windows 系统微软雅黑字体')
        cls.dest = Path('artifacts/desktop-v025' + ('' if cls.app.platformName() == 'windows' else '-' + cls.app.platformName()))
        cls.dest.mkdir(parents=True, exist_ok=True)
        cls.evidence = []

    @classmethod
    def tearDownClass(cls):
        (cls.dest / 'typography.json').write_text(json.dumps(dict(platform=cls.app.platformName(), family=READING_FAMILY,
            checks=cls.evidence, qa_system_sans_loaded=cls._qa_sans_font >= 0,
            live_model_calls=0, live_source_calls=0), ensure_ascii=False, indent=2), encoding='utf-8')
        if cls._qa_sans_font >= 0:
            QFontDatabase.removeApplicationFont(cls._qa_sans_font)

    def assert_reading_font(self, font):
        actual = QFontInfo(font)
        self.assertEqual(actual.family(), READING_FAMILY)
        self.assertFalse(actual.bold())

    def document_font(self, browser, text):
        cursor = browser.document().find(text)
        self.assertFalse(cursor.isNull(), text)
        return cursor.charFormat().font()

    def test_actual_reading_faces_across_surfaces_and_four_themes(self):
        card = self.cards()[0]
        item = self.store.get_item(card.property('articleId'))
        self.assert_reading_font(card.title_font)
        self.assert_reading_font(card.summary_font)
        self.assertNotEqual(QFontInfo(card.comment_button.font()).family(), READING_FAMILY)
        traditional = self.window.article_card(item)
        self.extra.append(traditional)
        for body in traditional.findChildren(TypesetLabel):
            self.assert_reading_font(body.font())
        card.comment_button.click()
        self.app.processEvents()
        panel = self.window._inline_panels[('feed', item['id'])]
        opinion = fixtures.OPINIONS.splitlines()[0].split('. ', 1)[1]
        self.assert_reading_font(self.document_font(panel.browser, opinion))
        self.assertNotIn('荐读', panel.browser.toPlainText())
        card.comment_button.click()
        self.window.open_article(item['id'], load_summary=False)
        self.settle()
        reader = self.window._reader_dialog
        for theme in ('desk', 'sky', 'stars', 'plain'):
            self.window.set_reading_theme(theme)
            self.app.processEvents()
            self.assert_reading_font(reader.title_label.font())
            self.assert_reading_font(self.document_font(reader.browser, item['summary'][:20]))
            if theme == 'desk':
                self.window.grab().save(str(self.dest / 'reader-page-wenkai.png'))
            if not reader.comments_expanded:
                reader.commentary_button.click()
            self.app.processEvents()
            self.assert_reading_font(self.document_font(reader.comments_panel.browser, opinion))
            self.assertNotIn('荐读', reader.comments_panel.browser.toPlainText())
            self.assertNotEqual(QFontInfo(reader.commentary_button.font()).family(), READING_FAMILY)
            if theme in ('desk', 'stars'):
                self.window.grab().save(str(self.dest / ('reading-' + theme + '-wenkai.png')))
            self.evidence.append(dict(theme=theme, reader=READING_FAMILY, comments=READING_FAMILY))

    def test_five_cards_and_wrapping_at_70_to_130_percent(self):
        for width, height in ((920, 650), (1280, 850)):
            for sidebar in (False, True):
                self.window.resize(width, height)
                self.window.set_assistant_visible(sidebar)
                self.settle()
                previous = None
                for zoom in (70, 100, 130):
                    self.window.set_reading_zoom(zoom)
                    self.window.feed_scroll.verticalScrollBar().setValue(0)
                    self.settle()
                    metric = self.window.feed_metrics()
                    self.assertGreaterEqual(metric['fully_visible'], 5, metric)
                    for row in metric['cards']:
                        self.assertLessEqual(row['content_height'], row['height'], row)
                    card = self.cards()[0]
                    self.assert_reading_font(card.summary_font)
                    self.assert_reading_font(card.title_font)
                    if previous:
                        self.assertGreaterEqual(card.summary_size, previous[0])
                        self.assertGreaterEqual(card.title_size, previous[1])
                    previous = (card.summary_size, card.title_size)
                    self.evidence.append(dict(width=width, height=height, sidebar=sidebar, zoom=zoom,
                        fully_visible=metric['fully_visible'], summary_size=card.summary_size, title_size=card.title_size))
                    if width == 1280 and not sidebar and zoom == 100:
                        self.window.grab().save(str(self.dest / 'feed-five-wenkai.png'))


if __name__ == '__main__':
    unittest.main()
