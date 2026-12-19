"""Ten-item selection and genuinely new automatic feed requests."""
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zhigeng.engine import Engine, select_items
from zhigeng.sources import build_item
from zhigeng.store import Store, DEFAULT_SETTINGS, SHANGHAI, now_iso


SOURCE = {'id':1, 'name':'本地测试来源', 'kind':'rss', 'url':'https://example.org/feed',
          'category':'时事', 'enabled':True}
TITLES = ['海洋观测船完成深海采样', '城市图书馆周末延时开放', '全球小麦供需报告公布',
          '古代陶器新发现展览开幕', '国家公园公布候鸟记录', '社区食堂改善老人服务',
          '铁路跨江大桥启动检测', '奥运游泳选手打破纪录', '气象卫星监测沙尘路径',
          '热带植物园保存珍稀种子', '国际象棋赛事进入决赛', '山区学校新增科学课程',
          '乡村戏剧节迎来青年导演', '医院公布新型药物实验']


def article(index, **changes):
    row = build_item(SOURCE, TITLES[index], f'https://example.org/{index}',
                     '这份本地测试材料包含具体事实、公开来源与背景说明，用于验证简报条数和新增筛选。'*7, now_iso())
    row.update(changes)
    return row


class TenItemSelectionTests(unittest.TestCase):
    def setUp(self):
        self.settings = {**deepcopy(DEFAULT_SETTINGS), 'max_items':10}

    def test_single_source_fills_ten_distinct_eligible_reports(self):
        rows = [article(i) for i in range(12)]
        selected = select_items(rows, self.settings, [])
        self.assertEqual(len(selected),10)
        self.assertEqual(len({row['id'] for row in selected}),10)

    def test_one_category_is_soft_preference_and_other_categories_still_get_first_pass(self):
        rows = [article(i, category='个人发展') for i in range(12)]
        self.assertEqual(len(select_items(rows, self.settings, [])),10)
        rows.append(article(12, source_id=2, category='生活见闻'))
        selected = select_items(rows, self.settings, [])
        self.assertEqual(len(selected),10)
        self.assertIn(rows[-1]['id'], [row['id'] for row in selected])

    def test_second_pass_keeps_blocklist_feedback_age_sent_and_title_dedup(self):
        now = datetime.now(SHANGHAI)
        rows = [article(i) for i in range(10)]
        self.settings['blocked_terms'] = ['小麦']
        rows[3]['feedback'] = 'unreliable'
        rows[4]['published_at'] = (now-timedelta(days=15)).isoformat()
        rows[5]['dismissed'] = True
        rows[6]['title'] = rows[0]['title']+'！'
        selected = select_items(rows, self.settings, rows, {rows[1]['id']})
        self.assertEqual({r['id'] for r in selected}, {rows[i]['id'] for i in (0,7,8,9)})


class OnlyNewRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.store.save_settings({'max_items':10, 'ai_enabled':True})
        for source in self.store.list_sources():
            self.store.delete_source(source['id'])
        self.store.upsert_source({k:v for k,v in SOURCE.items() if k!='id'})
        self.engine = Engine(self.store)
        self.sources = patch('zhigeng.engine.fetch_source', return_value=[])
        self.fetch = self.sources.start(); self.addCleanup(self.sources.stop)
        self.content = patch('zhigeng.engine.fetch_article_content', side_effect=AssertionError('No real network'))
        self.content.start(); self.addCleanup(self.content.stop)
        self.keys = patch('zhigeng.credentials.get_secret', side_effect=AssertionError('No credentials'))
        self.keys.start(); self.addCleanup(self.keys.stop)
        self.model = patch.object(self.engine, '_apply_ai', side_effect=lambda rows,*args,**kwargs:(rows,'测试模型适配器'))
        self.ai = self.model.start(); self.addCleanup(self.model.stop)
        self.comments = patch.object(self.engine, '_enrich_commentary', return_value=0)
        self.comments.start(); self.addCleanup(self.comments.stop)

    def old_issue(self, rows, *, deleted=False):
        date = (datetime.now(SHANGHAI)-timedelta(days=8)).isoformat()
        self.store.put_items(rows)
        self.store.save_digest({'id':'old-issue','created_at':date,'status':'ready',
                                'item_ids':[r['id'] for r in rows],'deleted':deleted})

    def test_automatic_mode_never_regenerates_older_sent_items_even_deleted_issue(self):
        for deleted in (False,True):
            with self.subTest(deleted=deleted):
                old = article(0)
                self.old_issue([old], deleted=deleted)
                self.fetch.return_value=[old]
                result=self.engine.refresh(only_new=True)
                self.assertEqual(result['item_ids'],[])
                self.assertEqual(result['id'],'')
                self.assertEqual(len(self.store.list_digests(None, include_deleted=True)),1)
                self.assertIn('未调用 AI',result['ai_status'])
        self.ai.assert_not_called()

    def test_topic_source_id_and_canonical_link_are_both_already_published(self):
        source = article(0)
        topic = dict(source,id='topic-snapshot',source_article_id=source['id'])
        linked = article(1,id='other-provider-id',url=source['url']+'?utm_source=other')
        self.old_issue([topic])
        self.fetch.return_value=[source,linked]
        result=self.engine.refresh(only_new=True)
        self.assertEqual(result['item_ids'],[])
        self.ai.assert_not_called()

    def test_unpublished_material_can_be_new_while_issued_material_is_not(self):
        old, fresh = article(0), article(1)
        self.old_issue([old])
        self.store.put_items([fresh])  # Collected before, but not yet in any brief.
        self.fetch.return_value=[old,fresh]
        result=self.engine.refresh(only_new=True)
        self.assertEqual(result['item_ids'],[fresh['id']])
        self.assertEqual(len(self.ai.call_args.args[0]),1)
        self.assertEqual(self.store.get_digest('old-issue')['item_ids'],[old['id']])

    def test_automatic_lookup_includes_references_beyond_recent_item_limit(self):
        source=article(0)
        topic=dict(source,id='old-topic',source_article_id=source['id'],fetched_at='2020-01-01T00:00:00+08:00')
        self.old_issue([topic])
        # Separate title and source identity ensure URL history is the guard.
        fetched=article(1,id='alternate-provider',url=source['url'])
        self.fetch.return_value=[fetched]
        with patch.object(self.store,'all_items',return_value=[fetched]):
            result=self.engine.refresh(only_new=True)
        self.assertEqual(result['item_ids'],[])
        self.ai.assert_not_called()

    def test_manual_mode_keeps_prior_seven_day_resend_behavior(self):
        old=article(0)
        self.old_issue([old])
        self.fetch.return_value=[old]
        result=self.engine.refresh()
        self.assertEqual(result['item_ids'],[old['id']])
        self.ai.assert_called_once()

    def test_failed_automatic_check_does_not_create_empty_issue(self):
        from zhigeng.sources import SourceError
        self.fetch.side_effect=SourceError('来源暂不可用')
        result=self.engine.refresh(only_new=True)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['id'],'')
        self.assertEqual(self.store.list_digests(None),[])
        self.assertIn('失败',self.store.list_sources()[0]['status'])
        self.ai.assert_not_called()

    def test_scheduled_empty_check_still_records_completed_slot(self):
        result=self.engine.refresh('2026-11-30:morning', only_new=True)
        self.assertEqual(result['status'],'ready')
        self.assertTrue(result['id'])
        self.assertIn('2026-11-30:morning',self.store.completed_slots())
        self.ai.assert_not_called()


if __name__=='__main__':
    unittest.main()
