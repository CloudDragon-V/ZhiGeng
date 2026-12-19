"""Prepared comments are published atomically, with grounded heading contracts."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng import ai, topic_digest
from zhigeng.appraisal import appraisal_entries, distinct_appraisals, has_complete_appraisal
from zhigeng.engine import Engine
from zhigeng.store import Store, now_iso
from zhigeng.sources import build_item
from test_inline_comments_backend_v022 import COMMENTS, FIVE
from test_reading_policy_v022 import body
import test_appraisal_style_v014 as route

TITLES = ['缓存替用户排队', '更新频率决定缓存寿命', '固定顺序便于预计算', '等待时间转成后台资源', '沿着操作记录耗时']
TITLED = '\n\n'.join(f'{i}.【{title}】{text}' for i,(title,text) in enumerate(zip(TITLES,COMMENTS),1))
PUBLIC = {'entries':[{'title':'真实来源对实验的解读','source':'样例媒体','author':'原作者','url':'https://example.org/comment', 'snippet':'具体解读来自署名公开材料。','type':'相关报道'}], 'errors':[], 'searched_at':now_iso()}


class AppraisalHeadingTests(unittest.TestCase):
    def test_tight_numbering_parses_title_and_body_without_mutating_old_text(self):
        self.assertTrue(has_complete_appraisal(TITLED))
        rows=appraisal_entries(TITLED)
        self.assertEqual([r['title'] for r in rows], TITLES)
        self.assertEqual([r['text'] for r in rows], COMMENTS)
        self.assertEqual(len(distinct_appraisals('1.5亿元用于建设。\n\n2.8亿元用于运营。')),1)

    def test_different_titles_cannot_disguise_duplicate_or_empty_bodies(self):
        value='\n\n'.join(f'{i}.【{title}】{COMMENTS[0]}' for i,title in enumerate(TITLES,1))
        self.assertEqual(len(distinct_appraisals(value)),1)
        self.assertFalse(has_complete_appraisal(value))
        self.assertFalse(has_complete_appraisal('\n\n'.join(f'{i}.【{title}】短句' for i,title in enumerate(TITLES,1))))

    def test_legacy_generic_and_defensive_titles_use_content_not_fixed_numbers(self):
        for text in (FIVE, TITLED.replace('缓存替用户排队','AI评议1'), TITLED.replace('缓存替用户排队','这并不意味着成功')):
            rows=appraisal_entries(text)
            self.assertTrue(rows)
            for row in rows:
                self.assertNotIn('AI评议',row['title'])
                self.assertNotIn('并不意味着',row['title'])
                self.assertTrue(row['text'])
        self.assertEqual(appraisal_entries(FIVE)[0]['title'], '预计算把重复工作移到准备阶段')

    def test_prompt_contract_has_direction_titles_emotion_and_grounded_domain_jumps(self):
        for phrase in ('【具体观点标题】','跨领域联系','历史到科学','联系的中间环节','按类比表达','轻巧的幽默','黑色幽默或地狱笑话','不补造事实'):
            self.assertIn(phrase,ai.APPRAISAL_STYLE_INSTRUCTIONS)
        self.assertIn('不先套五类固定栏目',ai.APPRAISAL_STYLE_INSTRUCTIONS)


class PreparedDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)); self.engine=Engine(self.store)
        for source in self.store.list_sources():self.store.delete_source(source['id'])
        self.store.upsert_source(route.SOURCE)
        source=self.store.list_sources()[0]
        self.row=build_item(source,'小麦城市与实验记录','https://example.org/article',body(850),now_iso())
        self.store.save_settings({'ai_enabled':True,'ai_provider':'openai','openai_model':'custom-text-model'})
        specs=[('zhigeng.credentials.get_secret',{'return_value':'fixture-not-a-key'}),
               ('zhigeng.engine.fetch_source',{'return_value':[self.row]}),
               ('zhigeng.topic_digest.fetch_source',{'return_value':[self.row]}),
               ('zhigeng.topic_digest.search_topic',{'return_value':[]}),
               ('zhigeng.engine.fetch_article_content',{'side_effect':AssertionError('Network blocked')}),
               ('zhigeng.topic_digest.fetch_article_content',{'side_effect':AssertionError('Network blocked')}),
               ('zhigeng.commentary.collect',{'return_value':PUBLIC}),
               ('zhigeng.ai._request_json',{'side_effect':route.respond})]
        self.mocks={}
        for name,kwargs in specs:
            handle=patch(name,**kwargs);self.mocks[name]=handle.start();self.addCleanup(handle.stop)
        handle=patch.object(route,'APPRAISAL',TITLED);handle.start();self.addCleanup(handle.stop)

    def test_regular_issue_has_ai_and_public_comments_before_save_and_needs_no_open_work(self):
        original=self.store.save_digest
        def save(issue):
            for key in issue['item_ids']:
                row=self.store.get_item(key)
                self.assertTrue(has_complete_appraisal(row['ai_appraisal']))
                self.assertEqual(row['ai_comments_status'],'ready')
                self.assertTrue(row['ai_appraisal_at'])
                self.assertEqual(row['commentary'],PUBLIC)
            original(issue)
        with patch.object(self.store,'save_digest',side_effect=save):issue=self.engine.refresh()
        self.assertEqual(issue['ai_comments_ready'],1)
        calls=self.mocks['zhigeng.ai._request_json'].call_count
        self.assertTrue(self.engine.ensure_inline_comments(issue['item_ids'][0])['cached'])
        self.assertEqual(self.mocks['zhigeng.ai._request_json'].call_count,calls)

    def test_topic_attaches_comments_before_atomic_commit(self):
        commit=topic_digest._commit
        def verified(store,issue,rows):
            self.assertFalse(store.get_item(rows[0]['id']))
            self.assertEqual(rows[0]['commentary'],PUBLIC)
            self.assertEqual(rows[0]['ai_comments_status'],'ready')
            return commit(store,issue,rows)
        with patch.object(topic_digest,'_commit',side_effect=verified) as committed:
            issue=self.engine.generate_topic_digest('小麦城市',max_items=1)
        committed.assert_called_once();self.assertEqual(issue['ai_comments_ready'],1)

    def test_incomplete_or_failed_model_is_explicit_and_never_retried_automatically(self):
        for output in (COMMENTS[0], ai.AIError('模拟连接中断')):
            with self.subTest(output=type(output).__name__):
                self.row['id']+='x';self.row['url']+='x'
                self.row['title']='实验缓存成本与排队机制' if isinstance(output,Exception) else '谷物记录与城邦账本'
                self.mocks['zhigeng.engine.fetch_source'].return_value=[dict(self.row)]
                request=self.mocks['zhigeng.ai._request_json'];request.reset_mock()
                request.side_effect=output if isinstance(output,Exception) else route.respond
                with patch.object(route,'APPRAISAL',output if isinstance(output,str) else TITLED):issue=self.engine.refresh()
                self.assertEqual(issue['status'],'failed')
                self.assertEqual(issue['ai_generation_failed'],1)
                self.assertEqual(issue['item_ids'],[])
                row=self.store.get_item(self.row['id'])
                self.assertEqual(row['ai_comments_status'],'failed')
                self.assertTrue(row.get('ai_comments_message'));self.assertTrue(row['summary'])
                request.assert_called_once()

    def test_missing_key_keeps_source_without_fabricated_comments(self):
        self.mocks['zhigeng.credentials.get_secret'].return_value=''
        issue=self.engine.refresh();row=self.store.get_item(issue['item_ids'][0])
        self.assertEqual(row['ai_comments_status'],'disabled')
        self.assertFalse(has_complete_appraisal(row.get('ai_appraisal')))
        self.mocks['zhigeng.ai._request_json'].assert_not_called()
        self.assertEqual(row['commentary'],PUBLIC)

    def test_background_summary_only_preserves_comments_and_their_time(self):
        row=dict(self.row,article_content=body(1500),ai_appraisal=FIVE,ai_appraisal_at='2026-12-01T12:00:00+08:00',ai_reason='原荐读理由')
        self.store.put_items([row])
        self.engine._apply_ai([row],self.store.get_settings(),lambda _:None,generate_comments=False)
        saved=self.store.get_item(row['id'])
        self.assertEqual(saved['ai_appraisal'],FIVE)
        self.assertEqual(saved['ai_reason'],'原荐读理由')
        self.assertEqual(saved['ai_appraisal_at'],row['ai_appraisal_at'])
        body_sent=self.mocks['zhigeng.ai._request_json'].call_args.args[1]
        self.assertIn('不生成评论',body_sent['instructions'])
        self.assertNotIn('荐读',body_sent['instructions'])

    def test_import_prepares_before_return_and_private_title_is_not_searched(self):
        key=self.engine.import_article('私人测试笔记','',body(800))
        saved=self.engine.prepare_import_comments(key)
        self.assertEqual(saved['status'],'ready')
        self.assertEqual(saved['item']['ai_comments_status'],'ready')
        self.mocks['zhigeng.commentary.collect'].assert_not_called()
        with patch.object(self.engine,'_apply_ai',side_effect=RuntimeError('fixture failure')):
            saved=self.engine.prepare_import_comments(key)
        self.assertEqual(saved['status'],'failed')
        self.assertTrue(saved['item']['content']);self.assertTrue(saved['item']['saved'])

    def test_comment_lookup_failure_is_recorded_before_publication(self):
        self.mocks['zhigeng.commentary.collect'].side_effect=RuntimeError('Network fixture failure')
        issue=self.engine.refresh();row=self.store.get_item(issue['item_ids'][0])
        self.assertTrue(row['commentary']['errors'])
        self.assertEqual(row['ai_comments_status'],'ready')


if __name__=='__main__':unittest.main()
