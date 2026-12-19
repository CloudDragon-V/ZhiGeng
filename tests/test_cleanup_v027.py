"""Explicit history cleanup preserves valid records and deleted identities."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from zhigeng.store import Store, LEGACY_CLEANUP_KEY, ENGLISH_SOURCES, ENGLISH_SOURCES_KEY, DEFAULT_SOURCES, now_iso
from zhigeng import topic_digest
from zhigeng.engine import Engine
from zhigeng.sources import canonical_url
from brief_fixture_v026 import LONG_BRIEF
from test_inline_comments_backend_v022 import FIVE


def row(id_, **patches):
    value = dict(id=id_, title='谷物记录与协作过程 ' + id_, summary='材料讨论粮食仓储和文字记录如何帮助人们交接事务。' * 5,
                 url='https://example.org/' + id_, ai_summary=LONG_BRIEF, ai_appraisal=FIVE,
                 category='时事', source_id=1, source_name='测试来源', fetched_at=now_iso(), read=False, saved=False)
    value.update(patches)
    return value


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def snapshot(self):
        with self.store._db() as db:
            names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            return {name: db.execute('SELECT * FROM ' + name + ' ORDER BY rowid').fetchall() for name in names}

    def populate(self):
        self.store.put_items([
            row('good', ai_summary='正文' * 500, saved=True, read=True),
            row('over4000', ai_summary='背景' * 2501),
            row('short', ai_summary='文 ' * 999, saved=True),
            row('few', ai_appraisal='\n'.join(FIVE.split('\n\n')[:4])),
            row('duplicates', ai_appraisal='\n'.join(f'{i}. 同样的一段评论复制多次仍然缺少独立的观点内容。' for i in range(1,6))),
            row('source-only', ai_summary='', article_content=LONG_BRIEF, commentary={'entries': [{'summary': LONG_BRIEF}] * 5}),
            row('already-deleted', ai_summary='', dismissed=True),
            row('hidden-saved', ai_summary='', dismissed=True, saved=True),
        ])
        for id_, ids, extra in [('mixed',['good','short','few'],{}), ('empty',['duplicates'],{}),
                               ('failed',[],{'status':'failed'}), ('old-deleted',['source-only'],{'deleted':True})]:
            digest = dict(id=id_, title='测试期', item_ids=ids, created_at=now_iso(), slot_key='fixture:'+id_, status='ready')
            digest.update(extra)
            self.store.save_digest(digest)
        session = self.store.create_assistant_session('测试对话')
        self.store.add_assistant_message(session['id'], 'user', '保留这条对话')
        self.store.finish_ai_call(self.store.reserve_ai_call(), 'completed', {'input_tokens': 11})
        self.store.set_ui_state('reading_anchor', {'id':'good','offset':7})

    def test_dry_run_counts_all_history_without_writes(self):
        self.populate()
        before = self.snapshot()
        report = self.store.cleanup_legacy_briefs(dry_run=True)
        self.assertFalse(report['applied'])
        self.assertFalse(report['already_applied'])
        self.assertEqual((report['items_examined'], report['compliant_count'], report['noncompliant_count']), (8,2,6))
        self.assertEqual((report['removed_count'],report['published_removed'],report['candidate_removed'],report['saved_removed']), (5,4,1,2))
        self.assertEqual(set(report['hidden_digest_ids']), {'empty','failed'})
        self.assertEqual(before,self.snapshot())

    def test_apply_clears_bad_saved_and_feed_but_preserves_valid_and_dedupe_refs(self):
        self.populate()
        before = self.snapshot()
        good = {id_: self.store.get_item(id_) for id_ in ['good','over4000']}
        report = self.store.cleanup_legacy_briefs()
        self.assertTrue(report['applied'])
        self.assertEqual([r['id'] for r in self.store.list_brief_items()], ['good'])
        self.assertEqual([r['id'] for r in self.store.list_items(saved_only=True)], ['good'])
        for id_ in report['removed_ids']:
            actual=self.store.get_item(id_)
            expected=json.loads(next(r[1] for r in before['items'] if r[0]==id_))
            expected.update(dismissed=True,saved=False)
            self.assertEqual(actual,expected)
        for id_, expected in good.items():
            self.assertEqual(self.store.get_item(id_),expected)
        self.assertEqual(self.store.get_digest('mixed')['item_ids'], ['good','short','few'])
        self.assertEqual(self.store.get_digest('mixed')['visible_item_count'],1)
        self.assertEqual(self.store.get_digest('failed')['status'],'failed')
        self.assertTrue(self.store.get_digest('failed')['deleted'])
        self.assertEqual(self.store.get_digest('old-deleted'),json.loads(next(r[1] for r in before['digests'] if r[0]=='old-deleted')))
        after=self.snapshot()
        for name in ('settings','sources','ai_calls','discussions','assistant_sessions','assistant_messages'):
            self.assertEqual(before[name],after[name],name)
        self.assertEqual(self.store.get_ui_state('reading_anchor'),{'id':'good','offset':7})
        self.assertEqual(self.store.get_ui_state(LEGACY_CLEANUP_KEY),report)

    def test_repeat_or_restart_does_not_clean_future_source_only_articles(self):
        self.populate()
        self.store.cleanup_legacy_briefs()
        self.store.put_items([row('new-source',ai_summary='',ai_appraisal='')])
        before=self.snapshot()
        reopened=Store(Path(self.temp.name))
        result=reopened.cleanup_legacy_briefs()
        self.assertTrue(result['already_applied'])
        self.assertFalse(result['applied'])
        self.assertFalse(reopened.get_item('new-source')['dismissed'])
        self.assertEqual(before,self.snapshot())

    def test_failed_digest_write_rolls_back_flags_and_once_marker(self):
        self.populate()
        before=self.snapshot()
        with self.store._db() as db:
            db.execute("CREATE TRIGGER deny_cleanup BEFORE UPDATE ON digests BEGIN SELECT RAISE(ABORT, 'fixture'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.cleanup_legacy_briefs()
        self.assertEqual(before,self.snapshot())
        self.assertIsNone(self.store.get_ui_state(LEGACY_CLEANUP_KEY))

    def test_refetch_preserves_removed_status(self):
        self.populate()
        self.store.cleanup_legacy_briefs()
        self.store.put_items([row('short',summary='更新后的来源正文。' * 30, saved=True,dismissed=False)])
        saved=self.store.get_item('short')
        self.assertTrue(saved['dismissed'])
        self.assertFalse(saved['saved'])

    def test_refresh_excludes_deleted_ids_aliases_and_urls_in_both_modes(self):
        for only_new in (False, True):
            with self.subTest(only_new=only_new), tempfile.TemporaryDirectory() as tmp:
                store = Store(Path(tmp))
                store.save_settings({'ai_enabled': False})
                old = [
                    row('old-unpublished', ai_summary='', url='https://example.org/deleted?utm_source=old'),
                    row('old-topic', ai_summary='', source_article_id='raw-deleted', url='https://example.org/published'),
                    row('old-same', ai_summary=''),
                ]
                for item in old:
                    item['fetched_at'] = '2020-01-01T08:00:00+08:00'
                store.put_items(old)
                store.save_digest(dict(id='old-issue', title='旧简报', item_ids=['old-topic'],
                                       created_at='2020-01-01T08:00:00+08:00', slot_key='', status='ready'))
                store.cleanup_legacy_briefs()
                store.put_items([row(f'recent-{i}', fetched_at='2021-01-01T08:00:00+08:00') for i in range(1501)])
                self.assertNotIn('old-unpublished', {item['id'] for item in store.all_items()})
                incoming = [
                    row('fresh-url-alias', url='https://example.org/deleted?utm_source=new'),
                    row('fresh-source-alias', source_article_id='old-unpublished', url='https://example.org/new-address'),
                    row('raw-deleted', url='https://example.org/changed-address'),
                    row('fresh-published-alias', url='https://example.org/published'),
                    row('old-same', url='https://example.org/changed-again'),
                    row('kept', title='望远镜测量遥远星系的光谱变化'),
                ]
                source = dict(id=1, name='测试来源', kind='rss', url='https://example.org/feed', enabled=True)
                engine = Engine(store)
                with patch.object(store, 'list_sources', return_value=[source]), \
                        patch('zhigeng.engine.fetch_source', return_value=incoming), \
                        patch('zhigeng.engine.fetch_article_content') as fetch_article, \
                        patch.object(engine, '_enrich_commentary', return_value=0):
                    digest = engine.refresh(only_new=only_new)
                self.assertEqual(digest['item_ids'], ['kept'])
                self.assertEqual(store.get_digest(digest['id'])['item_ids'], ['kept'])
                self.assertTrue(store.get_item('old-same')['dismissed'])
                with store._db() as db:
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM ai_calls').fetchone()[0], 0)
                fetch_article.assert_not_called()

    def test_old_topic_deletions_outside_history_window_are_excluded_by_id_and_url(self):
        old=row('old',ai_summary='',fetched_at='2020-01-01T08:00:00+08:00',url='https://example.org/deleted?utm_source=x')
        self.store.put_items([old])
        self.store.cleanup_legacy_briefs()
        self.store.put_items([row(f'recent-{i}') for i in range(1501)])
        self.assertNotIn('old',{r['id'] for r in self.store.all_items()})
        for source in self.store.list_sources():
            source['enabled']=False
            self.store.upsert_source(source)
        candidates=[row('new-alias',url='https://example.org/deleted'),row('old')]
        with patch.object(topic_digest,'search_topic',return_value=candidates), patch.object(topic_digest,'_allowed',return_value=True):
            result=topic_digest.collect_candidates(self.store,'测试',self.store.get_settings(),lambda _:None)
        ids={r['source_article_id'] for r in result[0]}
        self.assertNotIn('old',ids)
        self.assertNotIn('new-alias',ids)
        self.assertNotIn('https://example.org/deleted', {canonical_url(r['url']) for r in result[0]})

    def test_new_install_has_all_english_feeds_without_duplicates(self):
        sources=self.store.list_sources()
        self.assertEqual(len(sources),len(DEFAULT_SOURCES))
        self.assertEqual(len({row['url'] for row in sources}),len(sources))
        for expected in ENGLISH_SOURCES:
            actual=next(row for row in sources if row['url']==expected['url'])
            for key,value in expected.items(): self.assertEqual(actual[key],value)
        self.assertEqual(self.store.get_ui_state(ENGLISH_SOURCES_KEY)['added_ids'],[])

    def test_upgrade_adds_only_missing_english_sources_preserving_custom_disabled(self):
        urls=[source['url'] for source in ENGLISH_SOURCES]
        with self.store._db() as db:
            db.execute("DELETE FROM ui_state WHERE key=?",(ENGLISH_SOURCES_KEY,))
            for url in urls:
                db.execute("DELETE FROM sources WHERE json_extract(data,'$.url')=?",(url,))
        custom=dict(ENGLISH_SOURCES[0],name='我的英语订阅',enabled=False,url=urls[0]+'?utm_source=myself')
        existing_id=self.store.upsert_source(custom)
        before={r['id']:r for r in self.store.list_sources()}
        reopened=Store(Path(self.temp.name))
        after={r['id']:r for r in reopened.list_sources()}
        self.assertEqual(len(after),len(before)+len(ENGLISH_SOURCES)-1)
        for id_,value in before.items(): self.assertEqual(after[id_],value)
        self.assertFalse(after[existing_id]['enabled'])
        self.assertEqual(len(reopened.get_ui_state(ENGLISH_SOURCES_KEY)['added_ids']),len(ENGLISH_SOURCES)-1)
        stable=self.snapshot()
        Store(Path(self.temp.name))
        self.assertEqual(stable,self.snapshot())

    def test_deleted_english_source_is_not_recreated_after_migration(self):
        source=next(row for row in self.store.list_sources() if row['url']==ENGLISH_SOURCES[0]['url'])
        self.store.delete_source(source['id'])
        before=self.snapshot()
        reopened=Store(Path(self.temp.name))
        self.assertFalse(any(row['url']==source['url'] for row in reopened.list_sources()))
        self.assertEqual(before,self.snapshot())


if __name__=='__main__': unittest.main()
