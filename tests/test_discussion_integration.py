"""Actual docked widgets, plan execution, background routing and graceful quit."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from PySide6.QtGui import QCloseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from zhigeng.assistant_panel import _RUNNING
from zhigeng.engine import Engine
from zhigeng.store import Store
from zhigeng.ui import MainWindow, Worker


class DiscussionIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({'close_to_tray': False})
        rows = [{'id':f'integration-{i:02}', 'title':f'集成文章{i}', 'summary':'现有材料。'*30,
                 'ai_summary':'整理摘要内容。'*20, 'source_name':'测试材料', 'category':'时事',
                 'content_scope':'source_summary', 'saved':True,
                 'fetched_at':'2026-11-28T08:00:00+08:00'} for i in range(24)]
        self.store.put_items(rows)
        self.store.save_digest({'id':'integration', 'title':'测试简报', 'created_at':'2026-11-28T08:00:00+08:00',
                                'status':'ready', 'slot_key':'', 'item_ids':[row['id'] for row in rows]})
        self.errors, self.releases = [], []
        self.key_patch = patch('zhigeng.ui.get_secret', return_value='')
        self.error_patch = patch.object(sys, 'excepthook', side_effect=lambda kind,value,trace:self.errors.append(value))
        self.key_patch.start(); self.error_patch.start()
        self.window = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.window.resize(1180,820); self.window.show()
        self.panel = self.window.assistant_panel
        self.service = Mock()
        self.service.reply.return_value = {'reply':'普通回答', 'actions':[]}
        self.panel.service = self.service
        self.settle()

    def tearDown(self):
        for release in self.releases: release.set()
        if self.window.worker: self.window.worker.wait(3000)
        for worker in tuple(_RUNNING): worker.wait(3000)
        self.settle()
        self.window.timer.stop(); self.window.tray.hide(); self.window.deleteLater()
        self.settle()
        self.key_patch.stop(); self.error_patch.stop(); self.temp.cleanup()
        self.assertEqual(self.errors, [])

    def settle(self):
        self.app.processEvents(); QTest.qWait(45); self.app.processEvents()

    def wait_until(self, predicate):
        deadline = time.monotonic()+4
        while not predicate() and not self.errors and time.monotonic()<deadline: QTest.qWait(10)
        if self.errors: raise self.errors[0]
        self.assertTrue(predicate(), 'worker did not settle')

    def cards(self):
        layout = self.window.feed_layout
        return [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget() and layout.itemAt(i).widget().property('articleId')]

    def offset(self, id_):
        return next(card for card in self.cards() if card.property('articleId')==id_).y()-self.window.feed_scroll.verticalScrollBar().value()

    def send(self, text, actions=None):
        self.service.reply.return_value = {'reply':'准备处理你的安排', 'actions':actions or []}
        self.panel.input.setPlainText(text); self.panel.send_button.click()
        self.wait_until(lambda:not self.panel.busy); self.settle()

    def test_global_panel_opens_without_article_and_navigation_remains_available(self):
        self.window.open_discussion()
        self.assertTrue(self.panel.isVisible())
        self.assertIsNone(self.app.activeModalWidget())
        self.assertIsNone(self.window._assistant_context()['selected_article'])
        before = self.store.get_settings()
        self.send('你能帮我安排什么？')
        self.assertEqual(self.store.get_settings(),before)
        self.window.navigate(2)
        self.assertEqual(self.window.stack.currentIndex(),2)
        self.assertTrue(self.panel.isVisible())

    def test_card_context_preference_cas_undo_and_settings_editor_sync(self):
        before = self.store.get_settings()['profile']; after = before+' 多看机器人应用。'
        card = self.cards()[8]; id_ = card.property('articleId')
        menu = card.more_button.menu()
        self.assertIsNotNone(menu)
        next(action for action in menu.actions() if action.text()=='与 AI 聊聊').trigger()
        self.settle()
        self.assertEqual(self.panel.context_item['id'],id_)
        self.send('以后多看机器人应用',[{'type':'update_preferences','changes':{'profile':after}}])
        self.assertEqual(self.service.reply.call_args.kwargs['context']['selected_article']['id'],id_)
        self.assertEqual(self.store.get_settings()['profile'],after)
        self.assertEqual(self.window.profile_edit.toPlainText(),after)
        self.assertTrue(self.panel.undo_button.isEnabled())
        self.panel.undo_button.click(); self.settle()
        self.assertEqual(self.store.get_settings()['profile'],before)
        self.assertEqual(self.window.profile_edit.toPlainText(),before)
        self.assertEqual([r['role'] for r in self.store.list_assistant_messages(self.panel.current_session_id)],['user','assistant','system','system'])

    def test_reader_on_left_and_assistant_on_right_return_to_same_anchor(self):
        self.assertTrue(self.panel.isHidden())
        self.window.focus_assistant_button.click()
        self.settle()
        target,anchor = self.cards()[8:10]
        id_,anchor_id = target.property('articleId'),anchor.property('articleId')
        self.window.feed_scroll.verticalScrollBar().setValue(target.y()+10); self.settle()
        before = self.offset(anchor_id)
        target.open_reader(); self.settle()
        reader = self.window._reader_dialog
        self.assertIs(self.window.stack.currentWidget(),reader)
        self.assertFalse(reader.isWindow()); self.assertIsNone(self.app.activeModalWidget())
        self.assertTrue(self.panel.isVisible())
        self.panel.input.setPlainText('文章讨论草稿')
        self.assertEqual(self.window._assistant_context()['selected_article']['id'],id_)
        next(b for b in reader.findChildren(QPushButton) if b.text()=='读完了').click(); self.settle()
        self.assertIsNone(self.window._reader_dialog)
        self.assertEqual(self.window.stack.currentIndex(),0)
        self.assertAlmostEqual(self.offset(anchor_id),before,delta=3)
        self.assertTrue(self.store.get_item(id_)['read'])
        self.assertEqual(self.panel.input.toPlainText(),'文章讨论草稿')

    def test_arranging_preferences_and_flags_keeps_left_reader_position(self):
        id_ = self.cards()[0].property('articleId')
        self.store.update_item_ai(id_, '这一段用于检查边读边安排偏好时的正文位置。' * 160, '时事')
        self.window.open_article(id_); self.settle()
        reader = self.window._reader_dialog
        bar = reader.browser.verticalScrollBar()
        self.assertGreater(bar.maximum(), 400)
        bar.setValue(350); self.settle()
        before = bar.value()
        self.send('以后多看机器人', [{'type':'update_preferences','changes':{'profile':self.store.get_settings()['profile']+' 多看机器人。'}}])
        self.assertEqual(bar.value(), before)
        self.send('取消收藏这篇', [{'type':'set_item_state','target_id':id_,'changes':{'saved':False}}])
        self.assertEqual(bar.value(), before)
        self.assertEqual(reader.save_button.text(), '收藏这篇')
        self.panel.undo_button.click(); self.settle()
        self.assertEqual(reader.save_button.text(), '已收藏')
        self.assertEqual(bar.value(), before)

    def test_fold_navigation_and_session_switch_keep_drafts_and_conversations(self):
        first = self.panel.current_session_id
        self.send('第一段对话'); self.panel.input.setPlainText('未发送的草稿')
        self.window.set_assistant_visible(False); self.window.navigate(1); self.window.set_assistant_visible(True)
        self.settle(); self.assertEqual(self.panel.current_session_id,first)
        self.assertEqual(self.panel.input.toPlainText(),'未发送的草稿')
        self.panel.new_chat(); second = self.panel.current_session_id
        self.assertNotEqual(first,second); self.panel.input.setPlainText('第二段草稿')
        self.panel.session_combo.setCurrentIndex(self.panel.session_combo.findData(first)); self.settle()
        self.assertEqual(self.panel.input.toPlainText(),'未发送的草稿')
        self.assertEqual(len(self.store.list_assistant_messages(first)),2)
        self.panel.session_combo.setCurrentIndex(self.panel.session_combo.findData(second)); self.settle()
        self.assertEqual(self.panel.input.toPlainText(),'第二段草稿')

    def test_stop_drops_late_reply_and_never_applies_its_actions(self):
        release = threading.Event(); self.releases.append(release)
        before = self.store.get_settings()['profile']
        def delayed(*args,**kwargs):
            release.wait(3)
            return {'reply':'准备修改','actions':[{'type':'update_preferences','changes':{'profile':'不应保存'}}]}
        self.service.reply.side_effect = delayed
        self.panel.input.setPlainText('修改阅读偏好'); self.panel.send_message()
        self.assertTrue(self.panel.busy); self.panel.stop_generation(); release.set()
        self.wait_until(lambda:not self.panel.busy)
        self.assertEqual(self.store.get_settings()['profile'],before)
        rows = self.store.list_assistant_messages(self.panel.current_session_id)
        self.assertFalse(any(row['role']=='assistant' for row in rows)); self.assertIn('停止',rows[-1]['content'])

    def test_background_appraisal_result_goes_to_original_session(self):
        release = threading.Event(); self.releases.append(release)
        id_ = self.cards()[0].property('articleId'); self.window.open_discussion(id_)
        old_session = self.panel.current_session_id
        def appraise(item):
            release.wait(3)
            return '旧会话要求的独立评议'
        with patch('zhigeng.discussion.DiscussionService') as service:
            service.return_value.appraise.side_effect = appraise
            self.send('给这篇生成评议',[{'type':'appraise','target_id':id_}])
            self.assertTrue(self.window.busy); self.panel.new_chat(); new_session = self.panel.current_session_id
            self.assertNotEqual(old_session,new_session); release.set()
            self.wait_until(lambda:not self.window.busy)
        self.assertEqual(self.store.get_item(id_)['ai_appraisal'],'旧会话要求的独立评议')
        self.assertIn('AI 评议已保存',self.store.list_assistant_messages(old_session)[-1]['content'])
        self.assertEqual(self.store.list_assistant_messages(new_session),[])
        self.assertEqual(self.panel.current_session_id,new_session)

    def test_unsaved_preference_draft_survives_other_setting_change_and_blocks_same_field(self):
        persisted = self.store.get_settings()['profile']
        self.window.profile_edit.setPlainText('还没保存的个人偏好草稿')
        self.send('晚报改到21点',[{'type':'update_schedule','changes':{'evening_time':'21:00'}}])
        self.assertEqual(self.store.get_settings()['evening_time'],'21:00')
        self.assertEqual(self.window.profile_edit.toPlainText(),'还没保存的个人偏好草稿')
        self.send('以后只看机器人',[{'type':'update_preferences','changes':{'profile':'只看机器人'}}])
        self.assertEqual(self.store.get_settings()['profile'],persisted)
        self.assertEqual(self.window.profile_edit.toPlainText(),'还没保存的个人偏好草稿')
        self.assertIn('未执行',self.store.list_assistant_messages(self.panel.current_session_id)[-1]['content'])

    def test_topic_digest_worker_saves_issue_and_opens_it_without_changing_preferences(self):
        settings = self.store.get_settings()
        initial_ids = [row['id'] for row in self.store.list_digests()]
        def generate(topic, *, max_items, progress):
            self.assertEqual((topic, max_items), ('AI 大模型发展', 8))
            progress('正在整理主题材料')
            row = {'id':'topic-new', 'title':'大模型推理服务的新变化',
                   'summary':'专题测试材料。'*30, 'source_name':'测试来源', 'category':'个人发展',
                   'fetched_at':'2026-11-30T08:00:00+08:00'}
            self.store.put_items([row])
            issue = {'id':'topic-issue', 'title':'AI 大模型发展 · 主题简报',
                     'created_at':'2026-11-30T08:00:00+08:00', 'status':'ready',
                     'slot_key':'', 'item_ids':[row['id']], 'topic':topic}
            self.store.save_digest(issue)
            return issue
        self.window.engine.generate_topic_digest = Mock(side_effect=generate)
        self.window.change_category('生活见闻')
        self.send('帮我生成一期AI大模型发展的简报，8条',
                  [{'type':'generate_topic_digest','topic':'AI 大模型发展','max_items':8}])
        self.wait_until(lambda:not self.window.busy)
        self.assertEqual(self.window.selected_digest_id,'topic-issue')
        self.assertEqual(self.window.current_category,'全部')
        self.assertEqual([card.property('articleId') for card in self.cards()], ['topic-new'])
        self.assertEqual(self.store.get_settings(), settings)
        self.assertTrue(all(self.store.get_digest(id_) for id_ in initial_ids))
        self.assertIn('主题简报已保存，共 1 条', self.store.list_assistant_messages(self.panel.current_session_id)[-1]['content'])

    def test_topic_digest_completion_does_not_interrupt_reader_or_other_session(self):
        release = threading.Event(); self.releases.append(release)
        article = self.cards()[0].property('articleId')
        self.window.open_article(article); self.settle()
        reader = self.window._reader_dialog
        old_session = self.panel.current_session_id
        def generate(*args, **kwargs):
            release.wait(3)
            issue = {'id':'background-topic', 'title':'机器人 · 主题简报',
                     'created_at':'2026-11-30T08:00:00+08:00', 'status':'partial',
                     'slot_key':'', 'item_ids':[article], 'errors':['部分来源暂不可用']}
            self.store.save_digest(issue)
            return issue
        self.window.engine.generate_topic_digest = Mock(side_effect=generate)
        self.send('整理一期机器人主题简报',[{'type':'generate_topic_digest','topic':'机器人'}])
        self.panel.new_chat(); new_session = self.panel.current_session_id
        release.set(); self.wait_until(lambda:not self.window.busy)
        self.assertIs(self.window.stack.currentWidget(),reader)
        self.assertEqual(self.panel.current_session_id,new_session)
        self.assertIsNone(self.window.selected_digest_id)
        self.assertEqual(self.store.list_assistant_messages(new_session),[])
        self.assertIn('部分来源暂不可用',self.store.list_assistant_messages(old_session)[-1]['content'])

    def test_topic_digest_failure_does_not_claim_saved_or_replace_current_issue(self):
        self.window.selected_digest_id = 'integration'
        self.window.render_digest_choices()
        self.window.engine.generate_topic_digest = Mock(return_value={
            'status':'failed','item_ids':[], 'message':'模型连接失败', 'errors':[]})
        self.send('生成一期机器人简报',[{'type':'generate_topic_digest','topic':'机器人'}])
        self.wait_until(lambda:not self.window.busy)
        self.assertEqual(self.window.selected_digest_id,'integration')
        message = self.store.list_assistant_messages(self.panel.current_session_id)[-1]['content']
        self.assertIn('模型连接失败',message)
        self.assertNotIn('已保存',message)

    def check_shutdown(self, first):
        main_release,panel_release = threading.Event(),threading.Event(); self.releases.extend((main_release,panel_release))
        self.window._set_busy(True); self.window.worker = Worker(lambda progress:main_release.wait(3))
        self.window.worker.finished.connect(self.window._worker_finished); self.window.worker.start()
        def reply(*args,**kwargs):
            panel_release.wait(3)
            return {'reply':'完成回复','actions':[]}
        self.service.reply.side_effect=reply; self.panel.input.setPlainText('聊聊新闻'); self.panel.send_message()
        with patch.object(QApplication,'quit') as quit_app:
            event=QCloseEvent(); self.window.closeEvent(event)
            self.assertFalse(event.isAccepted()); self.assertTrue(self.window.pending_quit); quit_app.assert_not_called()
            if first=='main':
                main_release.set(); self.wait_until(lambda:not self.window.busy); quit_app.assert_not_called(); self.assertTrue(self.panel.busy)
            panel_release.set(); self.wait_until(lambda:not self.panel.busy)
            if first=='panel':
                quit_app.assert_not_called(); self.assertTrue(self.window.busy); main_release.set(); self.wait_until(lambda:not self.window.busy)
            self.wait_until(lambda:quit_app.called)
            self.assertIsNone(self.window.worker); self.assertFalse(_RUNNING)

    def test_quit_waits_for_main_then_panel(self): self.check_shutdown('main')
    def test_quit_waits_for_panel_then_main(self): self.check_shutdown('panel')


if __name__=='__main__': unittest.main()
