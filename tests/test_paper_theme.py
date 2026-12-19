"""Bundled font registration and safe mixed-language typesetting."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
import math

from PySide6.QtGui import QFontDatabase, QFontInfo, QRawFont, QTextDocument
from PySide6.QtWidgets import QApplication, QLabel

from zhigeng.paper_theme import TypesetLabel, book_font, ensure_fonts, READING_FAMILY


class PaperTypography(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bundled_reading_font_is_available_without_windows_installation(self):
        registered = ensure_fonts()
        self.assertIn(READING_FAMILY, registered)
        self.assertIs(registered, ensure_fonts())
        self.assertIn("Regular", QFontDatabase.styles(READING_FAMILY))
        self.assertEqual(QFontInfo(book_font(18)).styleName(), "Regular")
        self.assertEqual(QFontInfo(book_font(29, bold=True)).styleName(), "Regular")
        self.assertFalse(QFontInfo(book_font(29, bold=True)).bold())

    def test_actual_font_has_chinese_and_latin_glyphs_with_natural_tracking(self):
        font = book_font(18)
        raw = QRawFont.fromFont(font)
        self.assertEqual(QFontInfo(font).family(), READING_FAMILY)
        self.assertTrue(all(raw.supportsCharacter(ord(char)) for char in "知更简报AI工作台"))
        self.assertEqual(font.letterSpacing(), 0)

    def test_source_markup_stays_literal_after_font_styling_and_updates(self):
        text = '<img src="https://example.org/x"> AI & 中文\n第二段 <b>正文</b>'
        widget = TypesetLabel(text)
        document = QTextDocument()
        document.setHtml(QLabel.text(widget))
        self.assertEqual(document.toPlainText(), text)
        self.assertEqual(widget.text(), text)
        widget.setText('更新：<script>内容</script>')
        document.setHtml(QLabel.text(widget))
        self.assertEqual(document.toPlainText(), widget.text())
        widget.deleteLater()

    def test_mixed_text_baselines_use_pixel_size_and_wrapped_last_line_fits(self):
        text = ('AI 模型整理新闻时，需要保留原文的事实、时间和观点。'
                'Python developers compare accuracy, latency and reliability. '
                '机器人能否完成任务，还要看运行条件。') * 4
        for size, expected in ((15, 27), (17, 30)):
            for width in (230, 460):
                with self.subTest(size=size, width=width):
                    widget = TypesetLabel(text, font_size=size, line_height=175)
                    document = QTextDocument()
                    document.setDocumentMargin(0)
                    document.setHtml(QLabel.text(widget))
                    document.setTextWidth(width)
                    document.documentLayout().documentSize()
                    layout = document.begin().layout()
                    self.assertGreater(layout.lineCount(), 3)
                    baselines = [layout.lineAt(i).y() + layout.lineAt(i).ascent()
                                 for i in range(layout.lineCount())]
                    for first, second in zip(baselines, baselines[1:]):
                        self.assertAlmostEqual(second - first, expected, delta=0.1)
                    last_line = layout.lineAt(layout.lineCount() - 1)
                    self.assertGreaterEqual(widget.heightForWidth(width),
                                            math.ceil(last_line.y() + last_line.height()))
                    self.assertEqual(document.toPlainText(), text)
                    widget.deleteLater()


if __name__ == "__main__":
    unittest.main()
