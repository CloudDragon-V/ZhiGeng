"""Native Qt acceptance for bidirectional reader wheel and universal menus."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import ExitStack
from pathlib import Path
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QWidget
from zhigeng import ai, credentials
from zhigeng.engine import Engine
from zhigeng.reader_view import ArticleReaderDialog, ReaderWheelState
from zhigeng.ui import MainWindow, SourceDialog, ImportDialog
from zhigeng.store import Store
from test_reader_wheel_v020 import wheel, SHORT


def all_actions(menu):
    result = []
    for action in menu.actions():
        result.append(action)
        if action.menu():
            result.extend(all_actions(action.menu()))
    return result


class PreviousWheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.now = 100.0
        self.state = ReaderWheelState(clock=lambda: self.now)
        self.readers = []
        self.previous, self.next = Mock(), Mock()
        self.reader = self.make_reader()

    def make_reader(self, long=False, key="middle"):
        body = "\n\n".join(f"第{index + 1}组上滚测试记录：" + SHORT for index in range(80)) if long else SHORT
        item = dict(id=key, title="上滚阅读验收", summary=SHORT, ai_summary=body)
        if long:
            item["article_content"] = body
        reader = ArticleReaderDialog(item, Mock(), wheel_state=self.state)
        reader.resize(900, 760)
        reader.set_navigation("前一篇", "后一篇", 2, 3)
        reader.previous_requested.connect(self.previous)
        reader.next_requested.connect(self.next)
        reader.show()
        self.readers.append(reader)
        self.app.processEvents()
        QTest.qWait(15)
        return reader

    def tearDown(self):
        for reader in self.readers:
            reader.hide()
            reader.deleteLater()
        self.app.processEvents()

    def test_short_article_one_large_upward_notch_only_steps_once(self):
        self.assertEqual(self.reader.browser.verticalScrollBar().maximum(), 0)
        wheel(self.reader.browser.viewport(), 12000)
        for _ in range(8):
            self.now += .04
            wheel(self.reader.browser.viewport(), 120)
        self.previous.assert_called_once()
        self.next.assert_not_called()

    def test_long_text_scrolls_to_top_then_requires_new_gesture(self):
        reader = self.make_reader(long=True)
        bar = reader.browser.verticalScrollBar()
        self.assertGreater(bar.maximum(), 1000)
        bar.setValue(1000)
        wheel(reader.browser.viewport(), 120)
        self.assertLess(bar.value(), 1000)
        self.previous.assert_not_called()
        bar.setValue(5)
        self.now += .05
        wheel(reader.browser.viewport(), 1200)
        self.assertEqual(bar.value(), 0)
        self.now += .05
        wheel(reader.browser.viewport(), 120)
        self.previous.assert_not_called()
        self.now += .4
        wheel(reader.browser.viewport(), 120)
        self.previous.assert_called_once()

    def test_trackpad_momentum_and_same_burst_cannot_chain_after_replacement(self):
        wheel(self.reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollBegin)
        wheel(self.reader.browser.viewport(), 24, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.previous.assert_not_called()
        wheel(self.reader.browser.viewport(), 24, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.previous.assert_called_once()
        reader = self.make_reader(key="previous")
        self.now += 2
        wheel(reader.browser.viewport(), 250, pixel=True, phase=Qt.ScrollPhase.ScrollMomentum)
        wheel(reader.browser.viewport(), 250, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.previous.assert_called_once()
        wheel(reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollEnd)
        wheel(reader.browser.viewport(), 0, pixel=True, phase=Qt.ScrollPhase.ScrollBegin)
        wheel(reader.browser.viewport(), 48, pixel=True, phase=Qt.ScrollPhase.ScrollUpdate)
        self.assertEqual(self.previous.call_count, 2)

    def test_first_article_and_modifiers_never_wrap_or_trigger_next(self):
        self.reader.set_navigation("", "后文", 1, 3)
        wheel(self.reader.browser.viewport(), 1200)
        self.now += 1
        wheel(self.reader.paper, 120)
        self.reader.set_navigation("前文", "后文", 2, 3)
        for modifier in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier):
            self.now += 1
            wheel(self.reader.browser.viewport(), 120, modifiers=modifier)
        wheel(self.reader.browser.viewport(), y=120, x=30)
        self.reader.show_content(dict(self.reader._item, ai_summary=SHORT * 30))
        self.reader.resize(920, 770)
        self.app.processEvents()
        self.previous.assert_not_called()
        self.next.assert_not_called()

    def test_native_timestamps_and_switch_cooldown_block_queued_events(self):
        wheel(self.reader.browser.viewport(), 120, stamp=1000)
        self.now += 2
        wheel(self.reader.browser.viewport(), 120, stamp=1030)
        self.previous.assert_called_once()
        self.now += 1
        wheel(self.reader.browser.viewport(), 120, stamp=2000)
        self.assertEqual(self.previous.call_count, 2)


class ContextMenuAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.scope = ExitStack()
        temporary = self.scope.enter_context(tempfile.TemporaryDirectory(prefix="zhigeng-menu-qa-"))
        self.scope.enter_context(patch.object(credentials, "PREFIX", "ZhiGeng-QA/menu-" + uuid.uuid4().hex + "/"))
        self.scope.enter_context(patch("zhigeng.ui.get_secret", return_value=""))
        self.scope.enter_context(patch.object(credentials, "get_secret", return_value=""))
        self.transport = self.scope.enter_context(patch.object(ai, "urlopen", side_effect=AssertionError("Live AI blocked")))
        self.source_network = self.scope.enter_context(patch("zhigeng.engine.fetch_source", side_effect=AssertionError("Live sources blocked")))
        self.store = Store(Path(temporary))
        self.store.save_settings({"ai_enabled": False, "autostart": False, "schedule_enabled": False})
        self.rows = [dict(id=f"menu-{index:02d}", title=f"本地右键菜单验收 {index + 1}", summary=SHORT, ai_summary=SHORT,
                         source_name="测试材料", category="时事", url=f"https://example.org/menu/{index}",
                         fetched_at="2026-12-01T08:00:00+08:00", published_at="2026-12-01T08:00:00+08:00") for index in range(14)]
        self.store.put_items(self.rows)
        self.store.save_digest(dict(id="menu-issue", title="右键菜单测试", item_ids=[row["id"] for row in self.rows],
                                   status="ready", created_at="2026-12-01T08:00:00+08:00", slot_key=""))
        self.engine = Engine(self.store)
        self.engine.refresh = Mock(return_value=self.store.get_digest("menu-issue"))
        self.window = MainWindow(self.store, self.engine, auto_start=False)
        self.window._allow_system_changes = False
        self.window.resize(1180, 850)
        self.window.show()
        self.extra = []
        self.releases = []
        self.old_clipboard = self.app.clipboard().text()
        self.settle()

    def tearDown(self):
        if popup := self.app.activePopupWidget():
            popup.close()
        for release in self.releases:
            release.set()
        if self.window.worker:
            self.window.worker.wait(4000)
        self.app.processEvents()
        for extra in self.extra:
            extra.hide()
            extra.deleteLater()
        self.window.timer.stop()
        self.window.tray.hide()
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()
        self.app.clipboard().setText(self.old_clipboard)
        self.scope.close()

    def settle(self):
        self.app.processEvents()
        QTest.qWait(20)
        deadline = time.monotonic() + 2
        while self.window._position_pending and time.monotonic() < deadline:
            QTest.qWait(5)
        self.app.processEvents()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(predicate())

    def cards(self):
        return [self.window.feed_layout.itemAt(i).widget() for i in range(self.window.feed_layout.count())
                if self.window.feed_layout.itemAt(i).widget() and self.window.feed_layout.itemAt(i).widget().property("articleId")]

    def popup(self, target):
        if previous := self.app.activePopupWidget():
            previous.close()
        point = target.rect().center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, target.mapToGlobal(point))
        self.app.sendEvent(target, event)
        self.app.processEvents()
        menu = self.app.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        self.assertIn(menu.objectName(), ("globalContextMenu", "readerContextMenu"))
        self.assertEqual(menu.actions()[0].objectName(), "contextRefresh")
        self.assertEqual(menu.actions()[0].text(), "刷新排序")
        return menu

    def action(self, menu, name):
        return next(action for action in all_actions(menu) if action.objectName() == name)

    def native_edit(self, menu, name):
        variants = {"copy": ("复制", "Copy"), "paste": ("粘贴", "Paste"), "select": ("全选", "Select All")}[name]
        return next(action for action in all_actions(menu) if action.objectName() == "edit-" + ("select-all" if name == "select" else name)
                    or any(value.lower() in action.text().replace("&", "").lower() for value in variants))

    def test_each_main_page_and_owned_dialog_has_refresh_first_and_no_implicit_network(self):
        for index in range(4):
            self.window.navigate(index)
            self.settle()
            menu = self.popup(self.window.stack.currentWidget())
            self.assertEqual(str(menu.property("articleId") or ""), "")
            menu.close()
        self.window.set_assistant_visible(True)
        self.settle()
        for target in (self.window.assistant_panel, self.window.assistant_panel.input.viewport(), self.window.profile_edit.viewport()):
            self.popup(target).close()
        dialogs = [SourceDialog(parent=self.window), ImportDialog(parent=self.window)]
        self.extra.extend(dialogs)
        for dialog in dialogs:
            dialog.show()
            self.app.processEvents()
            menu = self.popup(dialog)
            self.assertEqual(str(menu.property("articleId") or ""), str(getattr(dialog, "item_id", "")))
            menu.close()
            if edit := dialog.findChild(QLineEdit):
                self.popup(edit).close()
            dialog.hide()
        self.engine.refresh.assert_not_called()
        self.transport.assert_not_called()
        self.source_network.assert_not_called()

    def test_fetch_action_uses_pipeline_once_and_disables_while_busy(self):
        release = threading.Event()
        self.releases.append(release)
        def delayed(**kwargs):
            release.wait(4)
            return self.store.get_digest("menu-issue")
        self.engine.refresh.side_effect = delayed
        menu = self.popup(self.window.stack.currentWidget())
        refresh = self.action(menu, "contextFetch")
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(refresh).center())
        self.wait_for(lambda: self.window.busy)
        busy_menu = self.popup(self.window.stack.currentWidget())
        self.assertFalse(self.action(busy_menu, "contextFetch").isEnabled())
        self.action(busy_menu, "contextFetch").trigger()
        busy_menu.close()
        release.set()
        self.wait_for(lambda: not self.window.busy)
        self.engine.refresh.assert_called_once()
        self.transport.assert_not_called()

    def test_modal_drafts_never_inherit_background_reader_article_or_navigation(self):
        item_id = self.rows[4]["id"]
        self.window.open_article(item_id)
        self.settle()
        settings_before = self.store.get_settings()
        for dialog in (SourceDialog(parent=self.window), ImportDialog(parent=self.window)):
            self.extra.append(dialog)
            dialog.setModal(True)
            dialog.show()
            self.app.processEvents()
            QTest.qWait(30)
            edit = dialog.name if isinstance(dialog, SourceDialog) else dialog.title_edit
            edit.setText("尚未保存的菜单测试草稿")
            menu = self.popup(edit)
            self.assertEqual(str(menu.property("articleId") or ""), "")
            names = {a.objectName() for a in all_actions(menu)}
            self.assertFalse(names & {"contextRead", "contextDelete", "contextRegenerate", "readerContextBack", "readerContextPrevious", "readerContextNext"})
            for name in ("contextPagesMenu", "contextFeedTools", "contextRefresh"):
                self.assertFalse(self.action(menu, name).isEnabled())
            self.action(menu, "contextFetch").trigger()
            menu.close()
            self.wait_for(lambda: not self.window.busy)
            self.assertEqual(edit.text(), "尚未保存的菜单测试草稿")
            self.assertTrue(dialog.isVisible())
            self.assertEqual(self.window._reader_dialog.item_id, item_id)
            dialog.hide()
            self.app.processEvents()
        self.assertEqual(self.store.get_settings(), settings_before)
        self.assertEqual(self.engine.refresh.call_count, 2)

    def test_comment_sheet_context_belongs_to_current_article_and_toggles_locally(self):
        self.window.open_article(self.rows[4]["id"], load_summary=False)
        self.window.open_article(self.rows[2]["id"], load_summary=False)
        self.settle()
        reader = self.window._reader_dialog
        reader.commentary_button.click()
        self.app.processEvents()
        menu = self.popup(reader.comments_panel.browser.viewport())
        self.assertEqual(menu.property("articleId"), self.rows[2]["id"])
        self.assertTrue(self.action(menu, "contextCommentary").isEnabled())
        self.action(menu, "contextCommentary").trigger()
        menu.close()
        self.assertFalse(reader.comments_expanded)
        self.assertEqual(reader.item_id, self.rows[2]["id"])
        self.assertFalse(self.window._inline_workers)
        self.transport.assert_not_called()
        self.source_network.assert_not_called()

    def test_delete_undo_and_regenerate_reuse_existing_store_and_worker_paths(self):
        target = self.cards()[2]
        item_id = target.property("articleId")
        menu = self.popup(target)
        self.action(menu, "contextDelete").trigger()
        menu.close()
        self.settle()
        self.assertTrue(self.store.get_item(item_id)["dismissed"])
        self.assertNotIn(item_id, [card.property("articleId") for card in self.cards()])
        menu = self.popup(self.window.stack.currentWidget())
        self.assertTrue(self.action(menu, "contextUndoDelete").isEnabled())
        self.action(menu, "contextUndoDelete").trigger()
        menu.close()
        self.settle()
        self.assertFalse(self.store.get_item(item_id)["dismissed"])
        target = next(card for card in self.cards() if card.property("articleId") == item_id)
        release = threading.Event()
        self.releases.append(release)
        def complete(requested_id, *, force=False, progress=None):
            release.wait(4)
            return {"item_id": requested_id, "item": self.store.get_item(requested_id), "status": "ready"}
        with patch.object(self.engine, "ensure_article_summary", side_effect=complete) as summarize:
            menu = self.popup(target)
            self.action(menu, "contextRegenerate").trigger()
            menu.close()
            self.wait_for(lambda: self.window.busy)
            self.assertEqual(self.window._reader_dialog.item_id, item_id)
            menu = self.popup(self.window._reader_dialog.browser.viewport())
            self.assertFalse(self.action(menu, "contextRegenerate").isEnabled())
            self.action(menu, "contextRegenerate").trigger()
            menu.close()
            release.set()
            self.wait_for(lambda: not self.window.busy)
            self.assertEqual(summarize.call_count, 1)
            self.assertEqual(summarize.call_args.args, (item_id,))
            self.assertIs(summarize.call_args.kwargs["force"], True)
        self.engine.refresh.assert_not_called()
        self.transport.assert_not_called()
        self.source_network.assert_not_called()

    def test_card_and_reader_actions_are_bound_to_real_article_and_global_pages_are_empty(self):
        target = self.cards()[3]
        item_id = target.property("articleId")
        with patch.object(self.window, "open_article") as opened:
            menu = self.popup(target)
            self.assertEqual(menu.property("articleId"), item_id)
            self.action(menu, "contextRead").trigger()
            opened.assert_called_once_with(item_id)
            menu.close()
        menu = self.popup(target)
        self.action(menu, "contextSave").trigger()
        self.assertTrue(self.store.get_item(item_id).get("saved"))
        menu.close()
        target = next(card for card in self.cards() if card.property("articleId") == item_id)
        for name, method in (("contextDelete", "delete_article"), ("contextRegenerate", "fetch_article_summary")):
            with patch.object(self.window, method) as called:
                menu = self.popup(target)
                self.action(menu, name).trigger()
                self.assertEqual(called.call_count, 1)
                self.assertEqual(called.call_args.args[0], item_id)
                menu.close()
        self.window.open_article(item_id)
        self.settle()
        reader = self.window._reader_dialog
        self.assertEqual(self.popup(reader.browser.viewport()).property("articleId"), item_id)
        self.window.navigate(3)
        self.settle()
        menu = self.popup(self.window.profile_edit.viewport())
        self.assertEqual(str(menu.property("articleId") or ""), "")
        for action in all_actions(menu):
            if action.objectName() in ("contextRead", "contextSave", "contextDelete", "contextRegenerate"):
                self.assertFalse(action.isEnabled())

    def test_native_copy_paste_selection_survive_and_password_cannot_copy(self):
        self.window.navigate(3)
        self.settle()
        edit = self.window.profile_edit
        edit.setPlainText("本地偏好测试，仅为菜单验收。")
        edit.selectAll()
        menu = self.popup(edit.viewport())
        self.native_edit(menu, "copy").trigger()
        self.assertEqual(self.app.clipboard().text(), "本地偏好测试，仅为菜单验收。")
        menu.close()
        self.app.clipboard().setText("更新后的本地偏好")
        self.native_edit(self.popup(edit.viewport()), "paste").trigger()
        self.assertEqual(edit.toPlainText(), "更新后的本地偏好")
        field = self.window.openai_key
        self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
        field.setText("fixture-secret-not-live")
        field.selectAll()
        self.app.clipboard().setText("clipboard sentinel")
        menu = self.popup(field)
        copy = self.native_edit(menu, "copy")
        self.assertFalse(copy.isEnabled())
        copy.trigger()
        self.assertEqual(self.app.clipboard().text(), "clipboard sentinel")

    def test_menu_navigation_theme_zoom_and_assistant_work_without_fetching(self):
        for index in range(4):
            self.action(self.popup(self.window.stack.currentWidget()), "contextPage" + str(index)).trigger()
            self.assertEqual(self.window.stack.currentIndex(), index)
        self.window.navigate(0)
        self.settle()
        for theme in ("desk", "sky", "stars", "plain"):
            menu = self.popup(self.window.stack.currentWidget())
            self.action(menu, "contextTheme_" + theme).trigger()
            menu.close()
            self.settle()
            self.assertEqual(self.window.reading_theme_id, theme)
            self.assertGreaterEqual(self.window.feed_metrics()["fully_visible"], 5)
        self.action(self.popup(self.window.stack.currentWidget()), "contextZoom130").trigger()
        self.settle()
        self.assertEqual(self.window._feed_zoom, 130)
        self.assertGreaterEqual(self.window.feed_metrics()["fully_visible"], 5)
        self.action(self.popup(self.window.stack.currentWidget()), "contextAssistant").trigger()
        self.settle()
        self.assertTrue(self.window.assistant_panel.isVisible())
        self.engine.refresh.assert_not_called()

    def test_upward_real_queue_preserves_feed_anchor_and_copy_in_reader(self):
        original_ids = [card.property("articleId") for card in self.cards()]
        bar = self.window.feed_scroll.verticalScrollBar()
        bar.setValue(self.cards()[6].y() + 8)
        self.settle()
        anchor_id = original_ids[8]
        def anchor_y():
            return next(card for card in self.cards() if card.property("articleId") == anchor_id).y() - bar.value()
        before = anchor_y()
        self.window.open_article(original_ids[6])
        self.settle()
        first = self.window._reader_dialog
        first.browser.verticalScrollBar().setValue(0)
        wheel(first.browser.viewport(), 120)
        self.settle()
        previous = self.window._reader_dialog
        self.assertEqual(previous.item_id, original_ids[5])
        self.assertIs(previous.wheel_state, first.wheel_state)
        wheel(previous.browser.viewport(), 12000)
        self.assertIs(previous, self.window._reader_dialog)
        previous.browser.selectAll()
        selected = previous.browser.textCursor().selectedText().replace("\u2029", "\n")
        menu = self.popup(previous.browser.viewport())
        self.native_edit(menu, "copy").trigger()
        self.assertEqual(self.app.clipboard().text(), selected)
        menu.close()
        previous.back_button.click()
        self.settle()
        self.assertIsNone(self.window._reader_dialog)
        self.assertEqual([card.property("articleId") for card in self.cards()], original_ids)
        self.assertAlmostEqual(anchor_y(), before, delta=4)
        self.engine.refresh.assert_not_called()


if __name__ == "__main__":
    unittest.main()
