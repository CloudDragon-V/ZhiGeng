"""Offline regression for a news RSS lead mistaken for a complete article."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from test_article_content import Response, public_dns
from test_inline_comments_ui_v022 import OPINIONS, public_record
from zhigeng.article_content import ArticleContentError, fetch_article_content, needs_article_content
from zhigeng.engine import Engine
from zhigeng.reading_policy import source_text, translation_fields
from zhigeng.sources import parse_rss
from zhigeng.store import Store, now_iso
from zhigeng.ui import MainWindow


FEED = dict(id=37, name="NPR · 新闻", kind="rss", category="时事", url="https://feeds.npr.org/1001/rss.xml")
URL = "https://www.npr.org/2026/12/13/nx-s1-1234567/library-reading-room"
LEAD = ("A rural library is turning its old freight depot into a reading room this winter. "
        "Local volunteers have built shelves, repaired the windows and collected books for the first opening.")
PARAGRAPHS = [
    LEAD,
    "The building had been vacant since freight service moved to the next town more than a decade ago. "
    "For most of that time, rain came in through a crack in the roof and the waiting room was locked.",
    "Last May students took measurements for the new shelves. The first set was too wide to fit through "
    "the front door, so they took it apart and carried each board inside separately.",
    "On opening day, the first visitor arrived on a bicycle and checked out an atlas of the county.",
]
FULL = "\n".join(PARAGRAPHS)
OTHER = ("A team of marine biologists returned to the island on Tuesday to count nesting seabirds. "
         "The team will compare the results with surveys from previous years.")
OLD_SUMMARY = "镇上的一座旧货运站将改建成图书室，志愿者修复了窗户，搭起书架，还为开馆筹集了第一批图书。"
PAGE = '<article><div id="storytext">' + ''.join(f'<p>{p}</p>' for p in PARAGRAPHS) + '</div></article>'


def news(*, body="", lead=LEAD, url=URL, title="Readers give an old rail depot a second life"):
    encoded = f"<content:encoded><![CDATA[<p>{body}</p>]]></content:encoded>" if body else ""
    xml = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
           f'<title>{title}</title><link>{url}</link><description><![CDATA[<p>{lead}</p>]]></description>'
           f'{encoded}</item></channel></rss>')
    item, = parse_rss(xml.encode(), FEED)
    return item


class NewsFixture(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value=""))
        self.ai = self.enterContext(patch("zhigeng.ai._request_json", side_effect=AssertionError("no live AI")))
        self.enterContext(patch("zhigeng.sources.urlopen", side_effect=AssertionError("no live RSS")))
        self.enterContext(patch("zhigeng.article_content.socket.getaddrinfo", side_effect=public_dns))
        self.http = self.enterContext(patch("zhigeng.article_content._open_article",
                                           return_value=Response(PAGE.encode(), url=URL)))
        self.fetch = self.enterContext(patch("zhigeng.engine.fetch_article_content", wraps=fetch_article_content))
        self.store = Store(Path(root))
        self.store.save_settings(dict(ai_enabled=False, schedule_enabled=False, autostart=False))
        self.engine = Engine(self.store)
        self.item = news()
        self.item.update(ai_summary=OLD_SUMMARY, ai_appraisal=OPINIONS, commentary=public_record(self.item),
                         ai_comments_status="ready", saved=True, feedback="useful", read=True,
                         **translation_fields(LEAD, "旧导语的译文"))
        self.iid = self.item["id"]
        self.store.put_items([self.item])
        self.addCleanup(self.ai.assert_not_called)

    def complete(self, item, *, force=False):
        rows, report = self.engine._complete_article_material([item], lambda _: None, force=force)
        return rows[0], report


class NewsMaterial(NewsFixture):
    def test_ordinary_rss_lead_and_old_model_text_both_require_the_page(self):
        self.assertEqual(len(LEAD), 182)
        self.assertEqual(self.item["source_kind"], "rss")
        self.assertEqual(self.item["content_scope"], "source_summary")
        self.assertEqual(self.item["summary"], LEAD)
        self.assertFalse(self.item.get("reading"))
        self.assertGreater(len(OLD_SUMMARY), 40)
        old_page = dict(self.item, article_content=LEAD, article_content_scope="source_summary",
                        content_fetch_status="partial")
        photo = dict(self.item, content_scope="source_full_text",
                     source_content=LEAD + "\n(Image credit: Local reporter)")
        for item in (news(), self.item, old_page, photo):
            with self.subTest(has_ai=bool(item.get("ai_summary")), page=item.get("article_content_scope")):
                self.assertTrue(needs_article_content(item))

    def test_fetch_full_page_once_and_keep_the_same_story_and_discussion_on_refetch(self):
        result, report = self.complete(self.item)
        self.assertEqual(report["succeeded"], [self.iid])
        self.assertEqual(result["article_content"], FULL)
        self.assertEqual(source_text(result), FULL)
        for key in ("ai_summary", "ai_translation", "translation_hash"):
            self.assertFalse(result.get(key), key)
        self.assertFalse(needs_article_content(result))
        self.assertEqual(self.store.put_items([news()]), 0)
        # The feed may still contain the same old lead when the local page is already available.
        saved, report = self.complete(news())
        self.assertEqual(report["requested"], 0)
        self.assertEqual(source_text(saved), FULL)
        for key in ("read", "saved", "feedback", "commentary", "ai_appraisal", "ai_comments_status"):
            self.assertEqual(saved.get(key), self.item[key], key)
        self.fetch.assert_called_once()
        self.http.assert_called_once()
        self.assertEqual(self.http.call_args.args[0].full_url, URL)

    def test_meta_or_article_repeating_only_the_lead_cannot_count_as_full_text(self):
        for page in (f'<meta name="description" content="{LEAD}">',
                     f'<meta property="og:description" content="{LEAD[:79]}">',
                     f'<article><p>{LEAD}</p></article>'):
            with self.subTest(page=page[:30]):
                self.http.return_value = Response(page.encode(), url=URL)
                saved, report = self.complete(self.item, force=True)
                self.assertEqual(report["requested"], 1)
                self.assertEqual(source_text(saved), LEAD)
                self.assertNotIn(saved.get("article_content_scope"), ("source_full_text", "article_full_text"))
                self.assertNotEqual(saved.get("content_fetch_status"), "ready")
                self.assertEqual(saved.get("commentary"), self.item["commentary"])

    def test_temporarily_unavailable_page_retains_the_lead_and_does_not_loop(self):
        self.fetch.side_effect = ArticleContentError("模拟网页无响应")
        failed, report = self.complete(self.item)
        self.assertEqual(report["failed"], [self.iid])
        self.assertEqual(source_text(failed), LEAD)
        self.assertEqual(failed.get("ai_appraisal"), OPINIONS)
        self.assertEqual(failed.get("commentary"), self.item["commentary"])
        # The same card can be opened and closed several times during a source outage.
        self.engine.ensure_article_summary(self.iid)
        self.fetch.assert_called_once()

    def test_meta_only_retry_cannot_replace_a_more_complete_copy(self):
        self.store.update_article_content(self.iid, dict(article_content=FULL, article_content_scope="source_full_text",
                                                          content_fetch_status="ready"))
        self.http.return_value = Response(f'<meta property="og:description" content="{LEAD}">'.encode(), url=URL)
        saved, _ = self.complete(self.item, force=True)
        self.assertEqual(source_text(saved), FULL)
        self.assertEqual(saved["article_content_scope"], "source_full_text")
        self.assertFalse(needs_article_content(saved))

    def test_full_text_in_the_feed_already_satisfies_the_reader(self):
        item = news(body=FULL, url=URL + "-full")
        self.store.put_items([item])
        self.assertEqual(item["content_scope"], "source_full_text")
        self.assertFalse(needs_article_content(item))
        saved, report = self.complete(item)
        self.assertEqual(source_text(saved), FULL)
        self.assertEqual(report["requested"], 0)
        self.fetch.assert_not_called()


class NewsReader(NewsFixture):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        other = news(lead=OTHER, body=OTHER + " The survey includes several new colonies discovered in June.",
                     url=URL + "-other", title="Biologists survey seabirds on the island")
        self.other = other["id"]
        self.store.put_items([other])
        self.store.save_digest(dict(id="old-rss", title="旧刊", created_at=now_iso(), status="ready",
                                    item_ids=[self.iid, self.other], slot_key=""))
        self.started, self.release = Event(), Event()

        def hold_request(item):
            self.started.set()
            if not self.release.wait(12):
                raise TimeoutError("test did not release page retrieval")
            return fetch_article_content(item)

        self.fetch.side_effect = hold_request
        self.window = MainWindow(self.store, self.engine, auto_start=False)
        self.window._allow_system_changes = False
        self.addCleanup(self.cleanup_window)
        self.window.resize(1150, 810)
        self.window.show()
        self.app.processEvents()

    def cleanup_window(self):
        self.release.set()
        if self.window.worker:
            self.window.worker.wait(5000)
            self.app.processEvents()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait_for(self, predicate):
        deadline = monotonic() + 6
        while not predicate() and monotonic() < deadline:
            QTest.qWait(10)
        self.app.processEvents()
        self.assertTrue(predicate())

    def card(self, iid):
        layout = self.window.feed_layout
        return next(card for i in range(layout.count())
                    if (card := layout.itemAt(i).widget()) and card.property("articleId") == iid)

    def test_expanding_old_lead_loads_the_page_in_place_then_reuses_it(self):
        QTest.mouseClick(self.card(self.iid).read_button, Qt.MouseButton.LeftButton)
        self.wait_for(self.started.is_set)
        expanded = self.card(self.iid)
        self.assertTrue(expanded.property("inlineExpanded"))
        self.assertIsNone(self.window._reader_dialog)
        self.release.set()
        self.wait_for(lambda: not self.window.busy)
        self.assertIs(self.card(self.iid), expanded)
        self.assertIn(FULL, expanded.browser.toPlainText())
        self.assertNotIn(OLD_SUMMARY, expanded.browser.toPlainText())
        expanded.read_button.click()
        self.card(self.iid).read_button.click()
        self.app.processEvents()
        self.assertIn(FULL, self.card(self.iid).browser.toPlainText())
        self.fetch.assert_called_once()

    def test_late_page_does_not_replace_the_current_article_after_return(self):
        self.window.open_article(self.iid)
        self.wait_for(self.started.is_set)
        self.window._reader_dialog.accept()
        self.app.processEvents()
        self.window.open_article(self.other)
        reader = self.window._reader_dialog
        self.assertIn(OTHER, reader.browser.toPlainText())
        self.release.set()
        self.wait_for(lambda: not self.window.busy)
        self.assertIs(self.window._reader_dialog, reader)
        self.assertEqual(reader.item_id, self.other)
        self.assertIn(OTHER, reader.browser.toPlainText())
        self.assertNotIn(PARAGRAPHS[-1], reader.browser.toPlainText())
        self.assertEqual(source_text(self.store.get_item(self.iid)), FULL)
        reader.accept()
        self.window.open_article(self.iid)
        self.app.processEvents()
        self.assertIn(FULL, self.window._reader_dialog.browser.toPlainText())
        self.fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
