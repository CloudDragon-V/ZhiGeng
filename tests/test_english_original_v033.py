"""Both list layouts and the reader use actual English material before any commentary."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel
from brief_fixture_v026 import LONG_BRIEF
from test_appraisal_style_v014 import APPRAISAL
from zhigeng.brief_presentation import display_summary, english_original
from zhigeng.ai import prepare_articles
from zhigeng.reading_policy import translation_source, translation_fields
from zhigeng.sources import parse_rss
from zhigeng.compact_card import CompactBriefCard
from zhigeng.engine import Engine
from zhigeng.paper_theme import TypesetLabel
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.store import Store, now_iso
from zhigeng.ui import MainWindow


OPENING = "At daybreak, the harbor master found a tiny paper boat tied to the end of the pier."
ENDING = "Inside the boat was a single dry match."
STORY = "\n".join([OPENING] + [
    f"On day {n} she returned to the water and followed a trail of lights toward the lighthouse."
    for n in range(1, 29)] + [ENDING])
BASE = dict(id="short-story", title="One Dry Match", saved=True, category="兴趣探索",
            source_name="Stories", source_id=3, url="https://example.org/paper-boat",
            content_scope="source_full_text", source_content=STORY, summary=OPENING,
            ai_summary=LONG_BRIEF, ai_appraisal=APPRAISAL, ai_quality="事实待核实")


class OriginalFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("No model calls")))
        self.enterContext(patch("zhigeng.engine.fetch_article_content", side_effect=AssertionError("No network")))
        self.reader = ArticleReaderDialog(BASE, lambda _: None)
        self.addCleanup(self.app.processEvents)
        self.addCleanup(self.reader.deleteLater)

    def show(self, row):
        snapshot = deepcopy(row)
        self.assertTrue(self.reader.show_content(row))
        self.assertEqual(row, snapshot)
        return self.reader.browser.toPlainText()

    def test_long_story_before_chinese_across_reopens_with_no_duplicate_body(self):
        for group in ("stories", "english", ""):
            row = dict(BASE, reading=group, verification={"verdict":"事实待核实"})
            self.assertTrue(display_summary(row).startswith(OPENING))
            passage = translation_source(row)
            row.update(translation_fields(passage, "天亮时，港务长在码头发现了一只小纸船。"))
            text = self.show(row)
            self.assertTrue(text.startswith("英文摘录\n" + passage))
            self.assertLess(text.index(passage), text.index("原文翻译"))
            self.assertLess(text.index("原文翻译"), text.index("中文摘要"))
            self.assertLess(text.index("中文摘要"), text.index(LONG_BRIEF[:20]))
            self.assertNotIn(ENDING, text)
            self.assertEqual(text.count(OPENING), 1)
            self.assertTrue(self.reader.source_action.isVisible())
            self.reader.source_action.trigger()
            self.assertIn(STORY, self.reader.browser.toPlainText())
            self.reader.source_action.trigger()
            self.assertIn("5", self.reader.commentary_button.text())
            self.assertNotIn("阅读提示", text)
            self.assertNotIn("事实待核实", text)
            self.assertNotIn("核查记录", text)

    def test_original_only_and_article_body_over_shorter_rss(self):
        row = dict(BASE, content="An old draft", article_content=STORY, source_content=OPENING, ai_summary="")
        self.assertIn(translation_source(row), self.show(row))
        self.assertEqual(self.show(dict(row, ai_summary=STORY)), self.show(row))
        self.assertEqual(self.show(dict(row, ai_summary=STORY+"\n"+LONG_BRIEF)).count(OPENING), 1)
        text = self.show(dict(row, article_content_scope="source_summary"))
        self.assertTrue(text.startswith("英文摘录\n"))
        self.assertNotIn("中文摘要", text)

    def test_long_feed_keeps_ending_without_sending_extra_text_to_model(self):
        long_story = "\n".join(f"Chapter {i}. {STORY}" for i in range(4))
        for field, limit in (("content", 6000), ("description", 1800)):
            xml = (f"<rss><channel><item><title>Paper</title><link>https://example.org/paper</link>"
                   f"<{field}>{long_story}</{field}></item></channel></rss>")
            source = dict(id=2, name="Fiction", category="兴趣探索", url="https://example.org/feed", kind="rss")
            item = parse_rss(xml.encode(), source)[0]
            self.assertEqual(english_original(item), long_story)
            request = prepare_articles([item])[0]
            self.assertLessEqual(len(request["summary"]), limit)
            self.assertTrue(request["source_text_truncated"])
            self.assertNotIn("source_content", request)
            self.assertNotIn(long_story, self.show(dict(item,id=BASE["id"])))
            self.reader.source_action.trigger()
            self.assertIn(long_story, self.reader.browser.toPlainText())
            self.reader.source_action.trigger()

    def test_reader_reaches_final_paragraph_in_both_languages(self):
        story = "\n".join(f"Chapter {i}. {STORY}" for i in range(130))
        self.assertGreater(len(story), 300000)
        result = self.show(dict(BASE, source_content=story))
        self.assertNotIn(story, result)
        self.reader.source_action.trigger()
        result = self.reader.browser.toPlainText()
        self.assertIn(story, result)
        self.assertEqual(result.count(ENDING), 130)
        self.reader.source_action.trigger()
        body = "\n".join(f"第{i}段。清晨的港口传来轮船的汽笛声，船上的人把一只纸船拴在了码头边。" for i in range(8500))
        self.assertGreater(len(body), 300000)
        self.show(dict(BASE, source_content=body, summary=body[:1800]))
        self.assertTrue(self.reader.source_action.isVisible())
        self.reader.source_button.click()
        self.assertTrue(self.reader.browser.toPlainText().endswith(body))

    def test_original_rss_excerpt_beats_old_local_teaser_and_does_not_invent_missing_text(self):
        row = dict(BASE, source_content="", summary=STORY, article_summary=OPENING, content_scope="source_summary")
        self.assertTrue(self.show(row).startswith("英文摘录\n"+translation_source(row)))
        self.reader.source_action.trigger()
        self.assertIn(STORY, self.reader.browser.toPlainText())
        self.reader.source_action.trigger()
        row.update(article_summary="",summary="",content_scope="title_only")
        text = self.show(row)
        self.assertNotIn("英文摘录", text)
        self.assertIn(LONG_BRIEF[:24], text)

    def test_chinese_tech_report_has_no_quality_label_or_duplicated_source(self):
        original = "Python、PyTorch 和 OpenAI API 都能用于测试。团队给出每批数据的准确率和耗时，公布了完整的设备配置与样本数量，供其他人独立复现。"
        row = dict(BASE, source_content=original, reading="english", ai_quality="情绪表达较多",
                   ai_summary=LONG_BRIEF+"\n阅读提示\n事实待核实")
        self.assertEqual(english_original(row), "")
        self.assertEqual(display_summary(row), original)
        text = self.show(row)
        self.assertEqual(text, original)
        for unwanted in (LONG_BRIEF[:24],"中文解读","情绪表达较多","阅读提示","事实待核实"):
            self.assertNotIn(unwanted,text)
        self.assertFalse(self.reader.source_action.isVisible())

    def test_compact_newspaper_and_saved_cards(self):
        st = Store(Path(self.enterContext(TemporaryDirectory())))
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        item = dict(BASE, fetched_at=now_iso())
        st.put_items([item])
        w = MainWindow(st, Engine(st), auto_start=False)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.tray.hide)
        self.addCleanup(w.timer.stop)
        compact = w._feed_card(item, 0, True)
        self.addCleanup(compact.deleteLater)
        self.assertIsInstance(compact, CompactBriefCard)
        self.assertTrue(compact.summary.startswith(OPENING))
        w.navigate(1)
        newspaper = w._feed_card(item, 0, False)
        self.addCleanup(newspaper.deleteLater)
        for card in (newspaper, w.saved_layout.itemAt(0).widget()):
            self.assertTrue(card.findChild(TypesetLabel).text().startswith(OPENING))
            text = " ".join(lbl.text() for lbl in card.findChildren(QLabel))
            self.assertNotIn("事实待核实", text)
            self.assertNotIn(LONG_BRIEF[:24], text)
