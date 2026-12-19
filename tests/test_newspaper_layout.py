"""Reading order and wrapping remain correct in both newspaper widths."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

from zhigeng.newspaper_layout import NewspaperLayout


class NewspaperLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = QWidget()
        self.layout = NewspaperLayout(self.host)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def article(self, title, body="正文。" * 40):
        frame = QFrame()
        frame.setObjectName("card")
        box = QVBoxLayout(frame)
        box.setContentsMargins(8, 8, 8, 8)
        box.addWidget(QLabel(title))
        text = QLabel(body)
        text.setWordWrap(True)
        box.addWidget(text)
        self.layout.addWidget(frame)
        return frame

    def arrange(self, width):
        self.host.resize(width, 700)
        self.host.show()
        self.app.processEvents()
        height = self.layout.heightForWidth(width)
        self.host.resize(width, height)
        self.layout.setGeometry(QRect(0, 0, width, height))
        return height

    def test_wide_lead_and_columns_preserve_insertion_order(self):
        lead = self.article("头条")
        second = self.article("第二条")
        third = self.article("第三条")
        fourth = self.article("第四条")
        self.arrange(1000)
        self.assertEqual(lead.width(), 1000)
        self.assertEqual(second.y(), third.y())
        self.assertLess(second.x(), third.x())
        self.assertLess(lead.geometry().bottom(), second.y())
        self.assertGreater(fourth.y(), second.geometry().bottom())
        self.assertEqual([self.layout.itemAt(i).widget() for i in range(4)], [lead, second, third, fourth])

    def test_narrow_switches_to_full_width_without_clipping_long_text(self):
        cards = [self.article("文章"), self.article("长篇", "详细的中文内容。" * 250), self.article("结尾")]
        self.arrange(1000)
        wide_long_height = cards[1].height()
        self.arrange(680)
        self.assertTrue(all(card.width() == 680 for card in cards))
        self.assertTrue(all(cards[i].geometry().bottom() < cards[i + 1].y() for i in range(2)))
        self.assertGreater(wide_long_height, cards[1].height())
        body = cards[1].findChildren(QLabel)[-1]
        self.assertGreaterEqual(body.height(), body.heightForWidth(body.width()))

    def test_read_section_flushes_partial_row_before_read_items(self):
        lead = self.article("未读头条")
        unread = self.article("未读余文")
        section = QLabel("已读简报")
        self.layout.addWidget(section)
        read_a = self.article("已读一")
        read_b = self.article("已读二")
        self.arrange(1000)
        self.assertGreater(section.y(), unread.geometry().bottom())
        self.assertEqual(section.width(), 1000)
        self.assertGreater(read_a.y(), section.geometry().bottom())
        self.assertEqual(read_a.y(), read_b.y())
        self.assertEqual([self.layout.itemAt(i).widget() for i in range(5)], [lead, unread, section, read_a, read_b])

    def test_explicit_lead_and_take_at_allow_existing_clear_and_load_more(self):
        first = self.article("一")
        second = self.article("二")
        second.setProperty("newspaperLead", True)
        self.layout.addStretch()
        self.arrange(1000)
        self.assertEqual(second.width(), 1000)
        self.assertGreater(second.y(), first.geometry().bottom())
        self.assertEqual(self.layout.count(), 3)
        self.assertIs(self.layout.takeAt(0).widget(), first)
        self.assertEqual(self.layout.count(), 2)
        self.assertIsNone(self.layout.itemAt(9))
        self.assertIsNone(self.layout.takeAt(-1))

    def test_editorial_feature_has_one_lead_beside_two_short_reads(self):
        self.layout.editorial = True
        lead = self.article("头条", "较长的报道。" * 90)
        lead.setProperty("newspaperLead", True)
        second = self.article("短读一", "摘要。" * 25)
        third = self.article("短读二", "摘要。" * 35)
        fourth = self.article("后续报道")
        self.arrange(1000)
        self.assertGreater(lead.width(), second.width())
        self.assertEqual(lead.y(), second.y())
        self.assertEqual(second.x(), third.x())
        self.assertGreater(third.y(), second.geometry().bottom())
        self.assertGreater(fourth.y(), max(lead.geometry().bottom(), third.geometry().bottom()))
        self.arrange(680)
        self.assertTrue(all(card.width() == 680 for card in (lead, second, third, fourth)))
        self.assertLess(lead.geometry().bottom(), second.y())

    def test_editorial_feature_stops_before_read_divider(self):
        self.layout.editorial = True
        lead = self.article("未读头条")
        lead.setProperty("newspaperLead", True)
        unread = self.article("未读短读")
        section = QLabel("已读简报")
        self.layout.addWidget(section)
        read = self.article("已读文章")
        self.arrange(1000)
        self.assertEqual(lead.y(), unread.y())
        self.assertGreater(section.y(), max(lead.geometry().bottom(), unread.geometry().bottom()))
        self.assertGreater(read.y(), section.geometry().bottom())


if __name__ == "__main__":
    unittest.main()
