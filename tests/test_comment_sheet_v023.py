"""0.23 cache-only comment sheet acceptance; all services isolated."""
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
import test_inline_comments_ui_v022 as old
import test_reader_menu_v021 as native

class CommentSheetTests(unittest.TestCase):
    setUp=old.InlineCommentTests.setUp
    tearDown=old.InlineCommentTests.tearDown
    cards=old.InlineCommentTests.cards
    settle=old.InlineCommentTests.settle
    wait_for=old.InlineCommentTests.wait_for
    replace_fixture=old.InlineCommentTests.replace_fixture
    measure_click=old.InlineCommentTests.measure_click
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.metrics=[]
        cls.dest=Path('artifacts/desktop-v025' + ('' if cls.app.platformName()=='windows' else '-'+cls.app.platformName()))
        cls.dest.mkdir(parents=True,exist_ok=True)
    @classmethod
    def tearDownClass(cls):
        (cls.dest/'sheet-response.json').write_text(json.dumps(dict(platform=cls.app.platformName(),measurements=cls.metrics,real_model_calls=0,real_source_calls=0),ensure_ascii=False,indent=2),encoding='utf-8')
    def test_empty_missing_and_failed_cache_never_start_requests_on_either_entry(self):
        iid=self.cards()[0].property('articleId')
        item=self.store.get_item(iid)
        item.update(ai_appraisal='',commentary={},ai_comments_status='failed',ai_comments_message='模型未完成')
        self.replace_fixture(item);self.window.render_feed();self.settle()
        self.cards()[0].comment_button.click();self.app.processEvents();QTest.qWait(60)
        self.assertTrue(self.window._inline_panels[('feed',iid)].isVisible())
        self.assertFalse(self.window._inline_workers)
        self.cards()[0].comment_button.click()
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog
        reader.commentary_button.click();self.app.processEvents();QTest.qWait(60)
        self.assertEqual(reader.comments_panel.count_label.text(),'0 条评论')
        self.assertNotIn('正在',reader.comments_panel.browser.toPlainText())
        reader.comments_panel.close_button.click()
        reader.commentary_button.click();self.app.processEvents()
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
        self.assertFalse(self.window._inline_workers)
    def test_reader_sheet_is_independent_compact_and_close_restores_article(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid)
        item['source_content']='\n\n'.join(f'第{n}组记录。'+item['summary'] for n in range(30))
        item['ai_summary']='\n\n'.join(f'第{n}组分析。'+item['summary'] for n in range(18))
        self.replace_fixture(item)
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog
        bar=reader.browser.verticalScrollBar();bar.setValue(180)
        before=bar.value();text=reader.browser.toPlainText()
        self.assertGreater(before,0)
        def verify():
            self.assertTrue(reader.comments_expanded)
            self.assertTrue(reader.comments_panel.isVisible())
            self.assertEqual(reader.comments_panel.count_label.text(),'6 条评论')
            self.assertEqual(reader.browser.toPlainText(),text)
            self.assertEqual(bar.value(),before)
            self.assertNotIn('AI 评议 ·',reader.comments_panel.browser.toPlainText())
            self.assertEqual(len(reader.comments_panel.displayed_records),6)
        self.measure_click(reader.commentary_button,verify,'reader_cached_sheet_open')
        self.window.grab().save(str(self.dest/'desk-reader-sheet.png'))
        reader.comments_panel.close_button.click();self.app.processEvents()
        self.assertFalse(reader.comments_expanded)
        self.assertEqual(bar.value(),before)
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
    def test_wheel_and_keyboard_stay_inside_sheet_at_both_edges(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid)
        item['commentary']['entries'][0]['summary']=item['summary']*15
        self.replace_fixture(item)
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog;reader.commentary_button.click();self.app.processEvents()
        panel=reader.comments_panel;bar=panel.browser.verticalScrollBar()
        self.assertGreater(bar.maximum(),0)
        native.wheel(panel.browser.viewport(),-120)
        self.assertGreater(bar.value(),0)
        bar.setValue(bar.maximum())
        for _ in range(3):native.wheel(panel.browser.viewport(),-1200)
        self.assertIs(self.window._reader_dialog,reader)
        bar.setValue(0)
        for _ in range(3):native.wheel(panel.browser.viewport(),1200)
        self.assertEqual(bar.value(),0)
        self.assertIs(self.window._reader_dialog,reader)
        native.wheel(reader.browser.viewport(),-120)
        self.assertGreater(bar.value(),0)
        self.assertEqual(reader.browser.verticalScrollBar().value(),0)
        QTest.keyClick(panel.browser,Qt.Key.Key_PageDown)
        self.assertIs(self.window._reader_dialog,reader)
        QTest.keyClick(panel.browser,Qt.Key.Key_Escape);self.app.processEvents()
        self.assertFalse(reader.comments_expanded)
    def test_sorting_is_local_stable_and_only_uses_real_timestamps(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid)
        first=old.public_record(item)['entries'][0]
        first.update(author='较早署名',title=item['title']+'：早期评论',published_at='2026-11-29T09:00:00+08:00')
        second=dict(first,author='较新署名',title=item['title']+'：近期解读',url=item['url']+'?comment=2',published_at='2026-12-01T10:00:00+08:00')
        item['commentary']['entries']=[first,second]
        self.replace_fixture(item)
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog;reader.commentary_button.click();self.app.processEvents()
        panel=reader.comments_panel;before=[r['title'] for r in panel.displayed_records if r['kind']=='ai']
        panel.sort_buttons['latest'].click();self.app.processEvents()
        self.assertEqual(panel.displayed_records[0]['author'],'较新署名')
        self.assertEqual([r['title'] for r in panel.displayed_records if r['kind']=='ai'],before)
        self.assertTrue(all(not r['date'] for r in panel.displayed_records if r['kind']=='ai'))
        panel.sort_buttons['default'].click();self.app.processEvents()
        self.assertEqual(panel.displayed_records[0]['kind'],'ai')
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
    def test_titled_cache_and_attributed_report_preview(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid)
        item['title']='从粮食账本到实验日志（本地排版样例）'
        item['summary']='早期文字记录了谷物入库、支出与税收。把物品、数量和交接人写下来，能让跨时间的协作有据可查。今天的实验日志也在记录数据版本、参数与结果，帮助团队复现一次发现。'
        item['source_content']=item['summary']
        item['ai_appraisal']='\n'.join([
            '1. 【记录让协作不靠记性】粮食账本把数量和交接关系固定下来，后来接手的人可以核对库存。实验日志记录数据版本和运行参数，也让复现少一次猜测。',
            '2. 【先记清过程，再谈自动化】工具可以代填表格，缺失的口径却会一路传到结果里。给记录补上日期、单位和来源，比换一个更漂亮的表格更能减少返工。',
            '3. 【标准决定了哪些事会被看见】账本擅长记录可计数的粮食，实验表格偏爱能量化的指标。设计记录模板时留一栏异常现象，能保住那些还来不及被分类的发现。',
            '4. 【记账也是权力的分配】谁有权填写、核对和改动一条记录，会影响后来的追责方式。团队共享日志时保留版本和修改人，可以少靠职位高低争论谁记得对。',
            '5. 【人类给记性配了外置硬盘】几千年过去，大家还是会问“上次那个参数到底是多少”。泥板换成云文档，忘写日志的人依然得在周会上临时考古。'])
        item['ai_reason']='把历史中的记录制度与今天的实验习惯放在一起，能找到可直接改进工作流程的小步骤。'
        report=old.public_record(item)
        report['entries'][0].update(kind='相关报道',source='本地排版样例',author='样例署名',
            title=item['title']+'：储粮清单如何帮助追踪交接',summary='本地测试文字：文章从交接环节解释记录的用途，强调数量、单位和责任人的对应关系。')
        item['commentary']=report
        self.replace_fixture(item)
        self.window.setWindowTitle('知更简报 · 本地排版样例')
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog;reader.commentary_button.click();self.app.processEvents()
        panel=reader.comments_panel;text=panel.browser.toPlainText()
        self.assertEqual(panel.count_label.text(),'6 条评论')
        self.assertEqual(panel.displayed_records[0]['title'],'记录让协作不靠记性')
        self.assertNotIn('【',panel.displayed_records[0]['text'])
        self.assertIn('相关报道',text);self.assertIn('本地排版样例',text)
        self.assertIn('储粮清单如何帮助追踪交接',text)
        self.window.grab().save(str(self.dest/'desk-titled-comments-local-fixture.png'))
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
    def test_native_copy_context_theme_resize_and_manual_refresh(self):
        iid=self.cards()[0].property('articleId')
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog;reader.commentary_button.click();self.app.processEvents()
        panel=reader.comments_panel
        for theme in ('desk','sky','stars','plain'):
            self.window.set_reading_theme(theme);self.app.processEvents()
            self.assertEqual(panel.theme_id,theme)
            self.assertEqual(panel.count_label.text(),'6 条评论')
            if theme=='stars':self.window.grab().save(str(self.dest/'stars-reader-sheet.png'))
        self.window.resize(860,680);self.app.processEvents()
        self.assertTrue(panel.rect().contains(panel.sheet.geometry()))
        panel.browser.selectAll()
        target=panel.browser.viewport();pos=target.rect().center()
        event=QContextMenuEvent(QContextMenuEvent.Reason.Mouse,pos,target.mapToGlobal(pos))
        self.app.sendEvent(target,event);self.app.processEvents()
        menu=self.app.activePopupWidget();self.assertIsInstance(menu,QMenu)
        self.assertEqual(menu.property('articleId'),iid)
        self.assertTrue(any('Copy' in a.text() or '复制' in a.text() for a in menu.actions()))
        menu.close()
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
        self.ai_calls.return_value=dict(status='ready',item=self.store.get_item(iid))
        panel.refresh_button.click();self.wait_for(lambda:not self.window._inline_workers)
        self.ai_calls.assert_called_once()
        self.assertIs(self.ai_calls.call_args.kwargs['force'],True)
        self.public_calls.assert_not_called()
    def test_import_preparation_is_independent_and_does_not_navigate_early(self):
        iid=self.rows[2]['id'];release=threading.Event();self.releases.append(release)
        sentinel=object();self.window.worker=sentinel;self.window.busy=True
        origin=self.window.stack.currentIndex()
        def prepare(*args,**kwargs):
            release.wait(5)
            return dict(item_id=iid, item=self.store.get_item(iid), status='ready', message='')
        try:
            with patch.object(self.engine,'prepare_import_comments',side_effect=prepare) as backend:
                self.window.prepare_import_comments(iid);self.window.prepare_import_comments(iid)
                self.app.processEvents()
                self.assertIs(self.window.worker,sentinel)
                self.assertEqual(self.window.stack.currentIndex(),origin)
                self.assertIn((iid,'import_prepare'),self.window._inline_workers)
                release.set();self.wait_for(lambda:not self.window._inline_workers)
                backend.assert_called_once()
                self.assertEqual(self.window.stack.currentIndex(),1)
                self.assertIs(self.window.worker,sentinel)
        finally:
            self.window.worker=None;self.window.busy=False

if __name__=='__main__':unittest.main()
