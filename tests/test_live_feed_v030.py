"""Manual arrivals run through the actual Qt worker and isolated SQLite store."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_desktop_v011 import seed
from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow


class RefreshDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        self.store = Store(Path(self.enterContext(TemporaryDirectory())))
        seed(self.store)
        self.engine = Engine(self.store)
        self.w = MainWindow(self.store, self.engine, auto_start=False)
        self.w.resize(760, 560)
        self.w.show()
        QTest.qWait(55)

    def tearDown(self):
        self.w.tray.hide()
        self.w.hide()
        self.w.deleteLater()
        self.app.processEvents()

    def test_direct_settings_on_small_window_with_chat_and_drafts(self):
        w = self.w
        w.set_assistant_visible(True)
        w.model_edit.setText("draft-model")
        w.deepseek_key.setText("draft")
        QTest.qWait(50)
        w.ai_settings_button.click()
        QTest.qWait(50)
        for field in (w.provider_combo, w.model_edit, w.list_models_button,
                      *w.key_fields.values(), *w.key_save_buttons.values()):
            visible = field.visibleRegion().boundingRect()
            self.assertEqual(visible.size(), field.size(), (field.objectName(), visible, field.rect()))
        self.assertEqual(w.model_edit.text(), "draft-model")
        self.assertEqual(w.deepseek_key.text(), "draft")
        self.assertTrue(self.store.get_ui_state("focus_assistant_expanded_v018"))
        self.assertTrue(w.save_settings_button.isVisible())

    def run_refresh(self, n, fail=False):
        w = self.w
        before = self.store.get_item("acceptance-00")

        def fetch(*, on_item, **kwargs):
            issue = dict(id="live", created_at="2026-12-12T12:00:00+08:00", item_ids=[], status="partial")
            for index in range(n):
                row = dict(before, id=f"new-{index}", url=f"https://example.org/new/{index}")
                self.store.put_items([row])
                issue = dict(issue, item_ids=[row["id"], *issue["item_ids"]])
                self.store.save_live_digest(issue, row)
                on_item(issue)
            if fail:
                raise RuntimeError("测试中断")
            return issue

        self.engine.refresh = fetch
        w.focus_fetch_button.click()
        self.assertTrue(w.worker.wait(5000))
        observed = []
        limit = time.monotonic() + 5
        while w.busy and time.monotonic() < limit:
            QTest.qWait(10)
            ids = [i for i in w._feed_ids if i.startswith("new-")]
            if ids and (not observed or observed[-1] != ids):
                observed.append(ids)
        self.assertIsNone(w.worker)
        self.assertIsNone(w._delivery)
        self.assertEqual(observed, [[f"new-{j}" for j in reversed(range(i+1))] for i in range(n)])
        self.assertEqual(len(set(w._feed_ids)), 18+n)
        self.assertEqual(w.focus_fetch_button.property("feedbackState"), "failed" if fail else "success")

    def test_burst_after_shuffle_appears_one_card_at_a_time(self):
        self.w.shuffle_feed_order()
        old = list(self.w._feed_ids)
        self.run_refresh(3)
        self.assertEqual(self.w._feed_ids, ["new-2", "new-1", "new-0"] + old)
        self.assertEqual(self.w._feed_ids, self.store.brief_page(shuffle_seed=self.w._feed_shuffle_seed)[1])

    def test_reordering_only_changes_local_order_not_card_identity(self):
        w = self.w
        def cards():
            return {w.feed_layout.itemAt(i).widget().property("articleId"): w.feed_layout.itemAt(i).widget()
                    for i in range(len(w._feed_ids))}
        before = cards()
        with patch.object(self.engine, "refresh") as fetch, patch.object(self.store, "brief_page") as query:
            w.focus_refresh_button.click()
            self.assertNotEqual(next(iter(before)), w._feed_ids[0])
            self.assertEqual(before, cards())
            fetch.assert_not_called()
            query.assert_not_called()

    def test_failed_refresh_still_paints_queued_entries(self):
        self.run_refresh(2, fail=True)
        self.assertEqual(self.store.list_digests()[0]["item_ids"], ["new-1", "new-0"])

    def test_no_new_content_preserves_shuffle(self):
        self.w.shuffle_feed_order()
        order = list(self.w._feed_ids)
        self.run_refresh(0)
        self.assertEqual(self.w._feed_ids, order)
