"""Current cached comment flows, attribution, and late-result isolation."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from zhigeng.ui import evidence_text
import test_inline_comments_ui_v022 as fixtures


class CommentaryFlows(unittest.TestCase):
    settle = fixtures.InlineCommentTests.settle
    wait_for = fixtures.InlineCommentTests.wait_for
    replace_fixture = fixtures.InlineCommentTests.replace_fixture
    tearDown = fixtures.InlineCommentTests.tearDown

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        fixtures.InlineCommentTests.setUp(self)
        self.iid = self.rows[0]['id']

    def open_comments(self, item_id=None):
        self.window.open_article(item_id or self.iid, load_summary=False)
        reader = self.window._reader_dialog
        reader.commentary_button.click()
        self.app.processEvents()
        return reader

    def test_card_has_discussion_action_and_no_repeated_disclaimer(self):
        item = self.store.get_item(self.iid)
        item['reason'] = '了解近期事件与背景；来源观点与事实仍需区分。'
        card = self.window.article_card(item)
        texts = ' '.join(widget.text() for widget in card.findChildren(QLabel))
        self.assertNotIn('未独立核实', texts)
        self.assertNotIn('来源观点与事实', texts)
        action = card.findChild(QPushButton, 'commentary_' + self.iid)
        with patch.object(self.window, 'open_commentary') as show:
            action.click()
            show.assert_called_once_with(self.iid)
        self.assertEqual(evidence_text({'ai_summary': '测试'}), 'AI 整理')
        card.deleteLater()

    def test_reopening_with_existing_history_does_not_generate_an_extra_paid_brief(self):
        with patch.object(self.window, 'check_schedule') as schedule, patch.object(self.window, 'fetch_briefs') as fetch:
            self.window._startup()
            schedule.assert_called_once()
            fetch.assert_not_called()

    def test_comment_result_renders_real_attribution_and_link(self):
        item = self.store.get_item(self.iid)
        record = fixtures.public_record(item)
        record['entries'][0].update(summary='原文摘录 <不是HTML指令>', author='署名作者')
        item['commentary'] = record
        self.replace_fixture(item)
        target = record['entries'][0]['url']
        with patch('zhigeng.ui.open_url') as opened:
            reader = self.open_comments()
            panel = reader.comments_panel
            text = panel.browser.toPlainText()
            self.assertIn('署名作者', text)
            self.assertIn('媒体解读', text)
            self.assertIn('原文摘录 <不是HTML指令>', text)
            panel.browser.anchorClicked.emit(QUrl(target))
            opened.assert_called_once_with(target)

    def test_failed_refresh_keeps_existing_comments(self):
        reader = self.open_comments()
        before = reader.comments_panel.browser.toPlainText()
        self.public_calls.side_effect = RuntimeError('测试连接失败')
        reader.comments_panel.public_button.click()
        self.wait_for(lambda: not self.window._inline_workers)
        self.assertEqual(reader.comments_panel.browser.toPlainText(), before)
        self.assertIn('测试连接失败', reader.comments_panel.status.text())

    def test_comment_query_routes_exact_item_without_saving_preferences(self):
        self.public_calls.return_value = {'entries': []}
        with patch.object(self.window, 'save_preferences') as save:
            self.window.fetch_inline_comments(self.iid, public=True)
            self.wait_for(lambda: not self.window._inline_workers)
            self.assertEqual(self.public_calls.call_args.args, (self.iid,))
            self.assertTrue(self.public_calls.call_args.kwargs['force'])
            save.assert_not_called()

    def test_closed_comments_are_not_reopened_on_completion(self):
        reader = self.open_comments()
        reader.comments_panel.close_button.click()
        self.window._inline_comment_done((self.iid, 'public'), {'entries': []})
        self.assertFalse(reader.comments_expanded)
        self.assertFalse(reader.comments_panel.isVisible())

    def test_late_result_and_error_do_not_overwrite_other_news(self):
        reader = self.open_comments(self.rows[1]['id'])
        before = reader.comments_panel.browser.toPlainText()
        self.window._inline_comment_done((self.iid, 'public'), {'entries': []})
        self.window._inline_comment_error((self.iid, 'public'), '旧文章检索失败')
        self.assertEqual(reader.comments_panel.browser.toPlainText(), before)
        self.assertNotIn('旧文章', reader.comments_panel.status.text())


if __name__ == '__main__':
    unittest.main()
