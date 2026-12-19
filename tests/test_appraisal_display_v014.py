"""Multiple appraisals remain readable, selectable and open the same article."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QLabel

from zhigeng.engine import Engine
from zhigeng.paper_theme import TypesetLabel
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.store import Store
from zhigeng.ui import MainWindow


class AppraisalDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zhigeng-appraisal-display-")
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({"schedule_enabled": False, "autostart": False, "ai_enabled": False})
        self.store.set_ui_state("assistant_expanded", False)
        self.item = {"id": "multiple-opinions", "title": "评议展示测试", "summary": "本地测试材料。" * 30,
                     "ai_summary": "有明确内容的摘要。" * 20, "content": "完整测试正文。" * 40,
                     "source_name": "本地测试", "category": "兴趣探索", "url": "",
                     "fetched_at": "2026-11-30T08:00:00+08:00", "published_at": "2026-11-30T08:00:00+08:00"}
        self.store.put_items([self.item])
        self.keys = patch("zhigeng.ui.get_secret", return_value="")
        self.keys.start()
        self.window = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.window._allow_system_changes = False
        self.cards = []
        self.readers = []

    def tearDown(self):
        for widget in self.readers + self.cards:
            widget.close()
            widget.deleteLater()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.deleteLater()
        QTest.qWait(30)
        self.app.processEvents()
        self.keys.stop()
        self.temp.cleanup()

    def card(self, appraisal, *, compact=False):
        card = self.window.article_card(dict(self.item, ai_appraisal=appraisal), compact=compact)
        self.cards.append(card)
        return card

    def test_one_to_five_entries_visible_in_full_card_and_reader(self):
        for count in range(1, 6):
            with self.subTest(count=count):
                entries = [f"角度{index}，" + "解释这一细节怎样影响实际选择。" * 6 for index in range(1, count + 1)]
                appraisal = "\n\n".join(f"{index}. {entry}" for index, entry in enumerate(entries, 1))
                card = self.card(appraisal)
                opinion = card.findChild(QFrame, "articleOpinion")
                bodies = opinion.findChildren(TypesetLabel)
                self.assertEqual(len(bodies), count)
                for entry, body in zip(entries, bodies):
                    self.assertIn(entry, body.text())
                heading = opinion.findChild(QLabel, "opinionHeading").text()
                self.assertEqual(heading, "AI 评议" + (f" · {count} 条" if count > 1 else ""))
                reader = ArticleReaderDialog(dict(self.item, ai_appraisal=appraisal), lambda _: None)
                self.readers.append(reader)
                text = reader.browser.toPlainText()
                for entry in entries:
                    self.assertIn(entry, text)

    def test_short_card_reports_remaining_entries(self):
        card = self.card("1. 第一条具体分析。\n\n2. 第二条不同角度。\n\n3. 第三条吐槽。", compact=True)
        opinion = card.findChild(QFrame, "articleOpinion")
        self.assertEqual(len(opinion.findChildren(TypesetLabel)), 1)
        self.assertEqual(opinion.findChild(QLabel, "opinionHeading").text(), "AI 评议 · 3 条")
        self.assertTrue(any(label.text() == "另有 2 条评议，点击展开阅读" for label in opinion.findChildren(QLabel)))

    def test_legacy_multiline_appraisal_is_preserved(self):
        old = "旧评议第一段。\n\n旧评议第二段，包含 <script> 字面文本。" + "长材料保留。" * 50
        card = self.card(old)
        bodies = card.findChild(QFrame, "articleOpinion").findChildren(TypesetLabel)
        self.assertEqual(len(bodies), 1)
        self.assertEqual(bodies[0].text(), old)

    def test_last_appraisal_is_also_an_article_click_surface(self):
        card = self.card("\n\n".join(f"{i}. 第{i}个不同角度的分析。" for i in range(1, 6)))
        card.resize(760, 620)
        card.show()
        QTest.qWait(40)
        last = card.findChild(QFrame, "articleOpinion").findChildren(TypesetLabel)[-1]
        with patch.object(self.window, "open_article") as opened:
            QTest.mouseClick(last, Qt.MouseButton.LeftButton, pos=last.rect().center())
            self.app.processEvents()
            opened.assert_called_once_with(self.item["id"])


if __name__ == "__main__":
    unittest.main()
