"""Inline comment interaction and latency checks with delayed isolated services."""
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import Mock, patch
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from zhigeng.commentary import COMMENTARY_MATCH_VERSION
from zhigeng.schedule import now_shanghai
from zhigeng.inline_comments import InlineCommentsPanel, comment_rows
from zhigeng.comment_count import comment_count
from zhigeng.compact_card import CompactBriefCard
import test_reader_menu_v021 as fixtures

OPINIONS = '\n'.join(f'{n}. {text}' for n, text in enumerate([
    '缓存让相同的购物请求直接复用结果，用户等待时间随之缩短。',
    '提前计算会增加准备阶段的工作量，运行成本需要一起衡量。',
    '商品库存持续变化，旧计算结果需要在失效时重新生成。',
    '短等待减少用户中途退出的机会，能改善购买流程的连续性。',
    '这类设计把计算时间从用户点击后移到准备阶段，可用于重复查询。'], 1))

def public_record(item):
    return dict(searched_at=now_shanghai().isoformat(), commentary_match_version=COMMENTARY_MATCH_VERSION,
                entries=[dict(title=item['title']+'：缓存分析', summary=item['summary'], source='本地评论测试', author='公开署名作者',
                              kind='观点评论', url=item['url']+'?comment=1')], errors=[])

class InlineCommentTests(unittest.TestCase):
    cards = fixtures.ContextMenuAcceptanceTests.cards
    settle = fixtures.ContextMenuAcceptanceTests.settle
    wait_for = fixtures.ContextMenuAcceptanceTests.wait_for
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.metrics = []
        cls.dest=Path('artifacts/desktop-v025' + ('' if cls.app.platformName()=='windows' else '-'+cls.app.platformName()))
        cls.dest.mkdir(parents=True,exist_ok=True)
    def setUp(self):
        fixtures.ContextMenuAcceptanceTests.setUp(self)
        self.ai_calls = self.scope.enter_context(patch.object(self.engine, 'ensure_inline_comments'))
        self.public_calls = self.scope.enter_context(patch.object(self.engine, 'find_commentary'))
        for row in self.rows:
            item = self.store.get_item(row['id'])
            item.update(ai_appraisal=OPINIONS, ai_reason='这篇文章便于理解缓存如何改变购物过程的等待时间。', commentary=public_record(item))
            self.replace_fixture(item)
        self.window.render_feed()
        self.settle()
    def replace_fixture(self, item):
        # Only the isolated temporary test database: bypass feed-merge retention
        # to establish intentionally old/missing editorial-cache states.
        with self.store._db() as db:
            db.execute('UPDATE items SET data=? WHERE id=?',(json.dumps(item,ensure_ascii=False),item['id']))

    def tearDown(self):
        for release in self.releases:
            release.set()
        deadline=time.monotonic()+6
        while self.window._inline_workers and time.monotonic()<deadline:
            QTest.qWait(10)
        self.assertFalse(self.window._inline_workers)
        self.transport.assert_not_called()
        self.source_network.assert_not_called()
        fixtures.ContextMenuAcceptanceTests.tearDown(self)
    @classmethod
    def tearDownClass(cls):
        (cls.dest/'inline-response.json').write_text(json.dumps(dict(platform=cls.app.platformName(),measurements=cls.metrics,live_model_requests=0),ensure_ascii=False,indent=2),encoding='utf-8')
    def panel(self, iid):
        return self.window._inline_panels[('feed',iid)]
    def measure_click(self, button, check, label):
        start=time.perf_counter()
        button.click()
        self.app.processEvents()
        check()
        ms=(time.perf_counter()-start)*1000
        self.metrics.append(dict(action=label,visible_complete_cached_content_ms=round(ms,2)))
        self.assertLess(ms,1000)
    def test_card_expands_below_in_place_then_restores_five_cards(self):
        card=self.cards()[0];iid=card.property('articleId')
        def verify():
            panel=self.panel(iid)
            self.assertTrue(panel.isVisible())
            self.assertEqual(self.window.stack.currentIndex(),0)
            self.assertIsNone(self.window._reader_dialog)
            self.assertGreaterEqual(panel.y(),card.y()+card.height())
            self.assertEqual(self.window.feed_scroll.verticalScrollBar().value(),0)
            self.assertEqual(card.y(),0)
            text=panel.browser.toPlainText()
            self.assertIn(OPINIONS.splitlines()[-1].split('. ',1)[1],text)
            self.assertNotIn('荐读',text)
            self.assertIn('公开署名作者',text)
            self.assertEqual(card.comment_button.text(),'收起评论 6')
        self.measure_click(card.comment_button,verify,'card_first_cached_expand')
        self.window.grab().save(str(self.dest/('card-inline-'+self.app.platformName()+'.png')))
        self.measure_click(card.comment_button,lambda:self.assertNotIn(('feed',iid),self.window._inline_panels),'card_collapse')
        self.settle()
        self.assertGreaterEqual(self.window.feed_metrics()['fully_visible'],5)
        self.assertEqual(self.window.feed_scroll.verticalScrollBar().value(),0)
        last=self.cards()[4];last_id=last.property('articleId')
        last.comment_button.click();self.app.processEvents()
        bar=self.window.feed_scroll.verticalScrollBar()
        self.assertGreater(bar.value(),0)
        self.assertGreaterEqual(last.y()-bar.value(),0)
        self.assertLess(self.panel(last_id).y()-bar.value(),self.window.feed_scroll.viewport().height())
        last.comment_button.click();self.settle()
        self.assertEqual(bar.value(),0)
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
    def test_reader_button_expands_under_full_short_source_and_collapses(self):
        iid=self.rows[0]['id'];item=self.store.get_item(iid)
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog
        self.assertIn(item['summary'],reader.browser.toPlainText())
        self.assertNotIn('AI 评议',reader.browser.toPlainText())
        self.assertNotIn('荐读',reader.browser.toPlainText())
        self.assertEqual(reader.commentary_button.text(),'评论 6')
        def verify():
            self.assertTrue(reader.comments_expanded)
            self.assertEqual(reader.commentary_button.text(),'收起评论 6')
            text=reader.comments_panel.browser.toPlainText()
            self.assertIn(OPINIONS.splitlines()[-1].split('. ',1)[1],text)
            self.assertIn('公开署名作者',text)
            self.assertNotIn('荐读',text)
        self.measure_click(reader.commentary_button,verify,'reader_first_cached_expand')
        self.window.grab().save(str(self.dest/('reader-inline-'+self.app.platformName()+'.png')))
        reader.commentary_button.click();self.app.processEvents()
        self.assertFalse(reader.comments_expanded)
        self.assertEqual(reader.commentary_button.text(),'评论 6')
        self.assertNotIn('AI 评议',reader.browser.toPlainText())
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
    def test_delayed_public_and_ai_finish_independently_without_duplicate_or_jump(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid)
        item['ai_appraisal']='';item['commentary']={};self.replace_fixture(item)
        ai_release=threading.Event();public_release=threading.Event();self.releases.extend([ai_release,public_release])
        def ai_work(*args,**kwargs):
            ai_release.wait(5)
            changed=self.store.get_item(iid);changed['ai_appraisal']=OPINIONS;self.store.save_appraisal(iid,OPINIONS)
            return dict(item_id=iid,status='ready',item=changed)
        def public_work(*args,**kwargs):
            public_release.wait(5)
            changed=self.store.get_item(iid);changed['commentary']=public_record(changed);self.store.save_commentary(iid,changed['commentary'])
            return changed['commentary']
        self.ai_calls.side_effect=ai_work;self.public_calls.side_effect=public_work
        card=self.cards()[0]
        self.measure_click(card.comment_button,lambda:self.assertTrue(self.panel(iid).isVisible()),'card_visible_before_delayed_network')
        self.ai_calls.assert_not_called();self.public_calls.assert_not_called()
        self.panel(iid).refresh_button.click();self.panel(iid).public_button.click()
        self.wait_for(lambda: len(self.window._inline_workers)==2)
        self.assertFalse(ai_release.is_set());self.assertFalse(public_release.is_set())
        self.assertEqual(card.comment_button.text(),'收起评论 0')
        card.comment_button.click();card.comment_button.click();self.app.processEvents()
        self.assertEqual(self.ai_calls.call_count,1);self.assertEqual(self.public_calls.call_count,1)
        public_release.set();self.wait_for(lambda:(iid,'public') not in self.window._inline_workers)
        self.assertIn('公开署名作者',self.panel(iid).browser.toPlainText())
        self.assertIn((iid,'ai'),self.window._inline_workers)
        self.assertEqual(card.comment_button.text(),'收起评论 1')
        reader_id=next(row['id'] for row in self.rows if row['id']!=iid)
        other=self.store.get_item(reader_id);other['ai_appraisal']='';other['commentary']={}
        self.replace_fixture(other)
        self.window.open_article(reader_id,load_summary=False)
        self.assertEqual(self.window._reader_dialog.commentary_button.text(),'评论 0')
        ai_release.set();self.wait_for(lambda:not self.window._inline_workers)
        self.assertEqual(self.window._reader_dialog.item_id,reader_id)
        self.assertEqual(self.window._reader_dialog.commentary_button.text(),'评论 0')
        self.assertEqual(card.comment_button.text(),'收起评论 6')
        self.assertIs(self.cards()[0],card)
        self.assertIn(OPINIONS.splitlines()[-1].split('. ',1)[1],self.panel(iid).browser.toPlainText())
    def test_stale_public_cache_refreshes_once_and_failure_retries_explicitly(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid)
        item['commentary']['searched_at']='2000-01-01T08:00:00+08:00';self.replace_fixture(item)
        self.public_calls.side_effect=RuntimeError('测试网络暂不可用')
        self.cards()[0].comment_button.click();self.app.processEvents()
        self.public_calls.assert_not_called()
        self.panel(iid).public_button.click()
        self.wait_for(lambda:not self.window._inline_workers)
        self.assertEqual(self.public_calls.call_count,1)
        self.assertIn('公开署名作者',self.panel(iid).browser.toPlainText())
        self.cards()[0].comment_button.click();self.cards()[0].comment_button.click();self.app.processEvents()
        self.assertEqual(self.public_calls.call_count,1)
        self.panel(iid).public_button.click();self.wait_for(lambda:not self.window._inline_workers)
        self.assertEqual(self.public_calls.call_count,2)
    def test_theme_and_settings_keep_expansion_and_draft(self):
        iid=self.cards()[0].property('articleId');self.cards()[0].comment_button.click();self.app.processEvents()
        self.window.profile_edit.setPlainText('还没有保存的阅读偏好')
        for theme in ('desk','sky','stars','plain'):
            self.window.set_reading_theme(theme);self.app.processEvents()
            self.assertIn(OPINIONS.splitlines()[-1].split('. ',1)[1],self.panel(iid).browser.toPlainText())
            self.assertEqual(self.window.profile_edit.toPlainText(),'还没有保存的阅读偏好')
            if theme=='stars':
                self.window.grab().save(str(self.dest/('stars-inline-'+self.app.platformName()+'.png')))
    def test_wheel_over_inline_document_scrolls_feed_and_reader_collapse_restores_passage(self):
        iid=self.cards()[0].property('articleId')
        self.cards()[0].comment_button.click();self.settle()
        bar=self.window.feed_scroll.verticalScrollBar()
        before=bar.value()
        fixtures.wheel(self.panel(iid).browser.viewport(),-120)
        self.app.processEvents()
        self.assertGreater(bar.value(),before)
        self.cards()[0].comment_button.click();self.settle()
        item=self.store.get_item(iid)
        item['source_content']=item['summary']*15
        item['ai_summary']=item['summary']*9
        self.replace_fixture(item)
        self.window.open_article(iid,load_summary=False);self.settle()
        reader=self.window._reader_dialog
        rbar=reader.browser.verticalScrollBar();rbar.setValue(170)
        before=rbar.value();self.assertGreater(before,0)
        reader.commentary_button.click();self.app.processEvents()
        reader.commentary_button.click();self.app.processEvents()
        self.assertLessEqual(abs(rbar.value()-before),3)

    def test_counts_use_displayed_distinct_comments_and_exclude_recommendation(self):
        item=self.store.get_item(self.rows[0]['id'])
        self.assertEqual(comment_count(dict(item,ai_appraisal='',commentary={},ai_reason='单独荐读')),0)
        entry=public_record(item)['entries'][0]
        item['commentary']['entries']=[entry,dict(entry),None,{'title':'不相关的内容','url':'javascript:alert(1)'}]
        self.assertEqual(comment_count(item),6)
        self.assertEqual(len(comment_rows(item)),6)  # Legacy recommendations are neither displayed nor counted.
        one=OPINIONS.splitlines()[0].split('. ',1)[1]
        item['ai_appraisal']='1. '+one+'\n2. '+one+'\n3. 这并不意味着技术已经成熟。'
        self.assertEqual(comment_count(item),2)
        self.assertEqual(len(comment_rows(item)),2)

    def test_narrow_compact_and_newspaper_saved_buttons_keep_count(self):
        item=self.store.get_item(self.rows[0]['id'])
        compact=CompactBriefCard(item,lambda:None,lambda _: '')
        self.extra.append(compact)
        compact.resize(300,144);compact.show();self.app.processEvents()
        self.assertEqual(compact.comment_button.text(),'6')
        self.assertIn('评论 6',compact.comment_button.toolTip())
        self.assertGreaterEqual(compact.comment_button.width(),30)
        for size in (70,100,130):
            compact.configure(144,size)
            self.assertEqual(compact.comment_button.text(),'6')
        self.window.store.set_item_flags(item['id'],saved=True)
        self.window.navigate(1)
        card=next(self.window.saved_layout.itemAt(i).widget() for i in range(self.window.saved_layout.count())
                  if self.window.saved_layout.itemAt(i).widget() and self.window.saved_layout.itemAt(i).widget().property('articleId')==item['id'])
        self.assertEqual(card.comment_button.text(),'评论 6')
        card.comment_button.click();self.app.processEvents()
        self.assertEqual(card.comment_button.text(),'收起评论 6')
        card.comment_button.click();self.app.processEvents()
        self.assertEqual(card.comment_button.text(),'评论 6')

    def test_quit_waits_for_inline_workers(self):
        iid=self.cards()[0].property('articleId');item=self.store.get_item(iid);item['ai_appraisal']='';self.replace_fixture(item)
        release=threading.Event();self.releases.append(release)
        self.ai_calls.side_effect=lambda *args,**kwargs:(release.wait(5) or dict(status='ready'))
        self.cards()[0].comment_button.click();self.app.processEvents()
        self.panel(iid).refresh_button.click()
        self.wait_for(lambda:bool(self.window._inline_workers))
        with patch.object(QApplication,'quit') as quit_app:
            self.window.quit_app();quit_app.assert_not_called()
            release.set();self.wait_for(lambda:not self.window._inline_workers)
            quit_app.assert_called_once()

if __name__=='__main__':
    unittest.main()
