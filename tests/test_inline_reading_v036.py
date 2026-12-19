"""Offline interaction tests for expandable desktop articles and title translation."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton

from test_inline_comments_ui_v022 import OPINIONS
from zhigeng.engine import Engine
from zhigeng import ai
from zhigeng.article_content import needs_article_content
from zhigeng.brief_presentation import display_summary
from test_translation_v034 import response
from zhigeng.reading_policy import translation_fields, translation_source
from zhigeng.store import Store, now_iso
from zhigeng.ui import MainWindow


LEFT = Qt.MouseButton.LeftButton
ORIGINAL = "\n".join(
    f"Day {i}. The last train had already crossed the river before we reached the station."
    for i in range(42))
TRANSLATION = "天刚亮，末班车已经过桥了。"
TITLE_ZH = "河对岸的末班车"


class ShortOriginal(unittest.TestCase):
    def test_short_completed_article_ignores_legacy_digest(self):
        text = "离开车站时，月台上只剩一只空箱子。"
        row = dict(id="micro", title="月台", source_content=text, content_scope="source_full_text",
                   ai_summary="早期自动扩写的文字。" * 20, url="https://example.org/story")
        self.assertEqual(display_summary(row), text)
        self.assertFalse(needs_article_content(row))
        self.assertTrue(needs_article_content(dict(row, source_content="查看原文", ai_summary="")))

    def test_short_schema_omits_generated_body_and_long_schema_requires_it(self):
        for provider in ("deepseek", "openai"):
            for length in (999, 1000, 1001):
                material = ("列车在周二早上出发，车厢里只坐了三个人。" * 80)[:length]
                item = dict(id="train", title="末班车", source_content=material, content_scope="source_full_text")
                answer = dict(id="train", category="时事", attention="知道就好", quality="正常", translation="", appraisal="")
                answer["impact"] = dict(event=1, reading=2, event_reason="没有乘坐这班车的安排。", reading_reason="能了解列车发车时间。")
                if length > 1000:
                    answer["summary"] = "乘客等了整整一夜，终于搭上了回乡的火车。" * 9
                with self.subTest(provider=provider, length=length), patch.object(
                        ai, "_request_json", return_value=response({"items":[answer]}, provider)) as request:
                    result, _ = ai.curate([item], "", "test-model", "test", provider=provider, include_comments=False)
                    payload = request.call_args.args[1]
                    if provider == "openai":
                        schema = payload["text"]["format"]["schema"]
                    else:
                        schema = json.loads(payload["messages"][0]["content"].split("（由程序再次校验）：")[-1])
                    fields = schema["properties"]["items"]["items"]
                    self.assertEqual("summary" in fields["properties"], length > 1000)
                    self.assertEqual("summary" in fields["required"], length > 1000)
                    self.assertEqual(result[0]["summary"], answer.get("summary", material))


class InlineReading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        self.secret = self.enterContext(patch("zhigeng.credentials.get_secret", return_value=""))
        self.model = self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("no live AI")))
        self.fetch = self.enterContext(patch("zhigeng.engine.fetch_article_content", side_effect=AssertionError("no network")))
        self.clipboard = self.enterContext(patch("zhigeng.reader_speech.QApplication")).clipboard.return_value
        self.store = store = Store(Path(folder))
        store.save_settings(dict(schedule_enabled=False, ai_enabled=False, autostart=False))
        now = now_iso()
        rows = []
        for n in range(16):
            title = TITLE_ZH if n == 13 else f"The last train across the river {n}"
            item = dict(id=f"train-{n}", title=title, saved=True,
                        summary=ORIGINAL[:150], source_content=ORIGINAL, content_scope="source_full_text",
                        source_name="Railway Review", url=f"https://example.org/train/{n}",
                        ai_appraisal=OPINIONS, category="兴趣探索", fetched_at=now, published_at=now)
            item.update(translation_fields(translation_source(item), TRANSLATION))
            rows.append(item)
        store.put_items(rows)
        store.save_digest(dict(id="trains", title="铁路故事", created_at=now, status="ready",
                               slot_key="", item_ids=[r["id"] for r in rows]))
        self.window = window = MainWindow(store, Engine(store), auto_start=False)
        window._allow_system_changes = False
        self.addCleanup(self.cleanup_window)
        window.resize(1150, 810)
        window.show()
        self.scroll = window.feed_scroll
        self.layout = window.feed_layout
        self.settle()

    def cleanup_window(self):
        if self.app.activePopupWidget():
            self.app.activePopupWidget().close()
        if self.window.worker:
            self.window.worker.wait(4000)
            self.app.processEvents()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def settle(self):
        for _ in range(4):
            self.app.processEvents()
        self.assertFalse(self.window._position_pending)

    def cards(self):
        return [card for n in range(self.layout.count()) if (card := self.layout.itemAt(n).widget())
                and card.property("articleId")]

    def card(self, iid):
        return next(c for c in self.cards() if c.property("articleId") == iid)

    def click(self, widget):
        self.assertTrue(widget.isVisible() and widget.isEnabled())
        QTest.mouseClick(widget, LEFT)
        self.settle()

    def expand(self, collapsed):
        iid = collapsed.property("articleId")
        page = self.window.stack.currentWidget()
        self.click(collapsed.findChild(QPushButton, "readArticle"))
        self.assertIsNone(self.window._reader_dialog)
        self.assertIs(self.window.stack.currentWidget(), page)
        card = self.card(iid)
        self.assertTrue(card.property("inlineExpanded"))
        self.assertTrue(self.store.get_item(iid)["read"])
        self.assertIn(ORIGINAL, card.browser.toPlainText())
        self.assertIn(TRANSLATION, card.browser.toPlainText())
        self.assertNotIn("展开全文", card.browser.toPlainText())
        self.assertEqual(card.browser.verticalScrollBar().maximum(), 0)
        self.assertGreater(card.height(), self.scroll.viewport().height())
        self.assertFalse(self.window.busy)
        return card

    def test_expand_and_collapse_in_each_layout_returns_to_the_same_slot(self):
        for mode in ("fitfive", "newspaper", "single", "saved"):
            with self.subTest(mode=mode):
                if mode == "saved":
                    self.window.navigate(1)
                    self.layout, self.scroll = self.window.saved_layout, self.window.saved_scroll
                else:
                    self.window.view_mode.setCurrentIndex(self.window.view_mode.findData(mode))
                self.settle()
                before = self.cards()
                ids = [card.property("articleId") for card in before]
                target, neighbour = before[6:8]
                bar = self.scroll.verticalScrollBar()
                bar.setValue(target.y() - 38)
                self.settle()
                top = target.y() - bar.value()
                opened = self.expand(target)
                self.assertIs(self.cards()[7], neighbour)
                self.assertGreaterEqual(neighbour.y(), opened.y() + opened.height() - 1)
                bar.setValue(opened.y() + opened.height() - self.scroll.viewport().height())
                self.click(opened.collapse_bottom)
                self.assertFalse(self.card(ids[6]).property("inlineExpanded"))
                self.assertEqual([card.property("articleId") for card in self.cards()], ids)
                self.assertAlmostEqual(self.card(ids[6]).y() - bar.value(), top, delta=3)
        self.fetch.assert_not_called()
        self.model.assert_not_called()

    def test_body_selection_copy_and_scroll_stay_in_the_feed(self):
        card = self.expand(self.cards()[0])
        view = card.browser.viewport()
        cursor = card.browser.document().find("The last train")
        end = card.browser.cursorRect(cursor).center()
        cursor.setPosition(cursor.selectionStart())
        start = card.browser.cursorRect(cursor).center()
        QTest.mousePress(view, LEFT, pos=start)
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, LEFT, pos=end)
        self.settle()
        bar = card.selection_toolbar
        self.assertTrue(bar.isVisible())
        self.assertTrue(view.visibleRegion().boundingRect().contains(bar.geometry()))
        self.click(bar.copy_button)
        self.clipboard.setText.assert_called_once_with("The last train")
        scrollbar = self.scroll.verticalScrollBar()
        before = scrollbar.value()
        QTest.wheelEvent(self.window.windowHandle(), view.mapTo(self.window, end), QPoint(0, -120))
        self.settle()
        self.assertGreater(scrollbar.value(), before)
        self.assertEqual(card.browser.verticalScrollBar().value(), 0)
        self.assertFalse(bar.isVisible())
        self.assertIsNone(self.window._reader_dialog)

    def test_comments_remain_below_article_across_theme_and_data_updates(self):
        target = self.cards()[0]
        iid = target.property("articleId")
        self.click(target.comment_button)
        panel = self.window._inline_panels[("feed", iid)]
        card = self.expand(target)
        self.assertTrue(panel.isVisible())
        self.assertGreaterEqual(panel.y(), card.y() + card.height() - 1)
        self.assertIn("收起评论", card.comment_button.text())
        self.window.set_reading_theme("stars", remember=False)
        self.click(card.like_button)
        self.assertIs(self.card(iid), card)
        self.assertTrue(card.like_button.isChecked())
        self.assertEqual(card.browser.property("readingTheme"), "stars")
        self.assertIs(self.window._inline_panels[("feed", iid)], panel)
        self.click(card.read_button)
        self.assertIs(self.window._inline_panels[("feed", iid)], panel)
        self.click(self.card(iid).comment_button)
        self.assertNotIn(("feed", iid), self.window._inline_panels)
        self.model.assert_not_called()

    def test_clicking_title_still_opens_separate_reader(self):
        card = self.expand(self.cards()[0])
        self.click(card.title_label)
        reader = self.window._reader_dialog
        self.assertEqual(reader.item_id, card.item_id)
        self.assertIs(self.window.stack.currentWidget(), reader)
        reader.accept()
        self.settle()
        self.assertIs(self.card(card.item_id), card)
        self.assertTrue(card.isVisible())

    def test_short_source_including_exact_boundary_wins_over_legacy_summary(self):
        story = "".join(f"第{day}天，河风吹动站台上的旧时刻表。几只海鸟停在候车棚上，等那列火车慢慢驶过。" for day in range(30))
        legacy = "旧版摘要把故事直接改写成了另一段话。" * 10
        for length in (210, 1000):
            with self.subTest(length=length):
                iid = self.cards()[0].property("articleId")
                body = story[:99] + "\n" + story[99:length - 1] + "。"
                self.assertEqual(len("".join(body.split())), length)
                self.store.update_article_content(iid, dict(article_content=body, article_content_scope="source_full_text"))
                self.store.update_item_ai(iid, legacy, "兴趣探索")
                self.window.render_feed()
                self.settle()
                target = self.card(iid)
                self.assertTrue(target.summary.startswith(story[:70]))
                self.click(target.read_button)
                card = self.card(iid)
                self.assertEqual(card.browser.toPlainText(), body)
                self.click(card.title_label)
                reader = self.window._reader_dialog
                self.assertEqual(reader.browser.toPlainText(), body)
                reader.accept()
                self.settle()
                self.click(self.card(iid).read_button)
        self.model.assert_not_called()
        self.fetch.assert_not_called()

    def translate_by_context(self, target, result):
        self.store.save_settings(dict(ai_enabled=True, ai_provider="openai", openai_model="test-model"))
        self.secret.return_value = "synthetic"
        self.model.side_effect = None
        output = json.dumps({"translation": result}, ensure_ascii=False)
        self.model.return_value = {"status": "completed", "output": [{"content": [{"type": "output_text", "text": output}]}]}
        pos = QPoint(26, 19)
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, target.mapToGlobal(pos))
        self.app.sendEvent(target, event)
        self.app.processEvents()
        menu = self.app.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        action = menu.findChild(QAction, "readerTranslateTitle")
        self.assertIsNotNone(action)
        self.assertTrue(action.isEnabled())
        menu.close()
        action.trigger()
        deadline = monotonic() + 5
        while self.window.busy and monotonic() < deadline:
            QTest.qWait(10)
        self.settle()
        self.assertFalse(self.window.busy)

    def test_right_click_title_translates_only_the_title_and_reuses_it(self):
        target = self.cards()[0]
        iid = target.property("articleId")
        title = self.store.get_item(iid)["title"]
        self.translate_by_context(target, TITLE_ZH)
        card = self.card(iid)
        self.assertTrue(card.title_translation.isVisible(), card.summary_status.text())
        self.assertEqual(card.title_label.text(), title)
        self.assertEqual(card.title_translation.text(), TITLE_ZH)
        self.assertLess(card.title_label.y(), card.title_translation.y())
        self.assertIn(TRANSLATION, card.browser.toPlainText())
        self.assertEqual(self.store.get_item(iid)["ai_translation"], TRANSLATION)
        self.click(card.title_button)
        self.assertTrue(card.title_translation.isHidden())
        self.click(card.title_button)
        self.assertTrue(card.title_translation.isVisible())
        self.model.assert_called_once()
        self.assertEqual(self.model.call_args.args[1]["input"], title)

    def test_standalone_title_context_translates_in_both_directions(self):
        for iid, result, language in (("train-4", TITLE_ZH, "简体中文"),
                                       ("train-13", "The last train across the river", "英文")):
            with self.subTest(iid=iid):
                self.model.reset_mock()
                self.window.open_article(iid, load_summary=False)
                self.settle()
                reader = self.window._reader_dialog
                title, before = reader.title_label.text(), reader.browser.toPlainText()
                self.translate_by_context(reader.title_label, result)
                self.assertTrue(reader.title_translation_panel.isVisible(), reader.summary_status.text())
                self.assertEqual(reader.title_label.text(), title)
                self.assertEqual(reader.title_translation_text.toPlainText(), result)
                self.assertEqual(reader.browser.toPlainText(), before)
                self.model.assert_called_once()
                payload = self.model.call_args.args[1]
                self.assertEqual(payload["input"], title)
                self.assertIn(language, payload["instructions"])
                reader.accept()
                self.settle()

    def test_late_title_response_cannot_leak_into_the_next_card(self):
        first = self.expand(self.cards()[0])
        iid = first.item_id
        with patch.object(self.window, "_start_worker") as start:
            self.click(first.title_button)
            start.assert_called_once()
            self.click(first.read_button)
            second = self.expand(self.cards()[1])
            self.window._worker_done(dict(item_id=iid, selection_translation=TITLE_ZH))
        self.assertTrue(second.title_translation.isHidden())
        self.assertFalse(self.card(iid).property("inlineExpanded"))
        self.assertIsNone(self.window._reader_dialog)
        self.model.assert_not_called()

    def test_wrap_uses_available_width_and_never_clips_last_line(self):
        t = self.cards()[0]
        iid = t.property("articleId")
        sample = ("A traveller waits at the gate for the last train to return. " * 12 + "By midnight, the platform was empty.")
        item = self.store.get_item(iid)
        item.update(source_content=sample, summary=sample, ai_translation="", translation_hash="")
        self.store.put_items([item])
        self.click(t.read_button)
        card = self.card(iid)
        for width in (1130, 730, 1180):
            self.window.resize(width, 780)
            self.settle()
            view = card.browser
            self.assertIn("the platform was empty.", view.toPlainText())
            self.assertAlmostEqual(view.document().textWidth(), view.viewport().width(), delta=1)
            self.assertEqual(view.verticalScrollBar().maximum(), 0)
            self.assertLess(view.height() - view.document().size().height(), 12)


if __name__ == "__main__":
    unittest.main()
