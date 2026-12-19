"""Five distinct AI comments, independent cache and concurrent-click behavior."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from zhigeng import ai
from zhigeng.appraisal import distinct_appraisals, has_complete_appraisal
from zhigeng.discussion import DiscussionService
from zhigeng.engine import Engine
from zhigeng.store import Store
from test_reading_policy_v022 import item
import test_appraisal_style_v014 as route

COMMENTS = [
    '预计算把重复工作移到准备阶段，读者可以据此理解等待时间从哪里减少。',
    '缓存命中之后才有这次提速，更新频繁的商品数据需要考虑结果何时失效。',
    '购物清单有固定顺序时，提前生成结果便于后续直接读取已有内容。',
    '用户端的等待被压缩，服务端仍要为那些提前执行的任务安排资源。',
    '体验优化落在一次具体操作上，产品团队可以沿着这个环节继续记录耗时。',
]
FIVE = '\n\n'.join(f'{i}. {text}' for i, text in enumerate(COMMENTS, 1))


class InlineCommentsBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name)); self.engine = Engine(self.store)
        self.row = item(900, ai_appraisal='已有的评议需要保留。', ai_reason='这篇说明预计算如何减少用户等待。')
        self.store.put_items([self.row])

    def tearDown(self): self.temp.cleanup()

    def test_exact_and_near_duplicates_cannot_fill_five_slots(self):
        text = '\n\n'.join(f'{i}. {COMMENTS[0]}' for i in range(1, 6))
        self.assertEqual(len(distinct_appraisals(text)), 1)
        self.assertFalse(has_complete_appraisal(text))
        similar = FIVE.replace(COMMENTS[4], COMMENTS[0][:-1] + '！')
        self.assertFalse(has_complete_appraisal(similar))
        self.assertTrue(has_complete_appraisal(FIVE))
        self.assertFalse(has_complete_appraisal('\n\n'.join(f'{i}. 第{i}点。' for i in range(1, 6))))

    def test_complete_cache_returns_without_network_or_model(self):
        self.store.save_appraisal(self.row['id'], FIVE)
        with patch.object(DiscussionService, 'appraise', side_effect=AssertionError('cached')) as generate:
            result = self.engine.ensure_inline_comments(self.row['id'])
        self.assertEqual(result['status'], 'ready'); self.assertTrue(result['cached'])
        generate.assert_not_called()

    def test_missing_comments_generate_only_appraisal_and_preserve_source_reason(self):
        before = self.store.get_item(self.row['id'])
        with patch.object(DiscussionService, 'appraise', return_value=FIVE) as generate, \
             patch.object(self.engine, '_apply_ai', side_effect=AssertionError('No summary')), \
             patch.object(self.engine, 'find_commentary', side_effect=AssertionError('Independent public path')):
            result = self.engine.ensure_inline_comments(self.row['id'])
        self.assertEqual(result['status'], 'ready'); self.assertFalse(result['cached'])
        generate.assert_called_once()
        for key in ('article_content', 'ai_summary', 'ai_reason', 'summary'):
            self.assertEqual(result['item'][key], before[key])
        self.assertEqual(distinct_appraisals(result['item']['ai_appraisal']), COMMENTS)

    def test_failure_or_incomplete_response_keeps_cache_and_can_retry(self):
        before = self.store.get_item(self.row['id'])
        for failure in (ai.AIError('连接中断'), None):
            with patch.object(DiscussionService, 'appraise', side_effect=failure, return_value=COMMENTS[0]):
                result = self.engine.ensure_inline_comments(self.row['id'])
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(self.store.get_item(self.row['id']), before)
        with patch.object(DiscussionService, 'appraise', return_value=FIVE):
            self.assertEqual(self.engine.ensure_inline_comments(self.row['id'], force=True)['status'], 'ready')

    def test_simultaneous_clicks_start_one_request_without_waiting_ui_thread(self):
        entered, release = threading.Event(), threading.Event()
        def delayed(_):
            entered.set(); release.wait(3); return FIVE
        with patch.object(DiscussionService, 'appraise', side_effect=delayed) as generate, ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.engine.ensure_inline_comments, self.row['id'])
            self.assertTrue(entered.wait(2))
            busy = self.engine.ensure_inline_comments(self.row['id'])
            self.assertEqual(busy['status'], 'busy')
            release.set(); self.assertEqual(future.result(timeout=3)['status'], 'ready')
            generate.assert_called_once()

    def test_source_changed_during_generation_wins_over_late_comments(self):
        def changed(_):
            self.store.put_items([dict(self.row, article_content=self.row['article_content'] + '新增重要条件。')])
            return FIVE
        with patch.object(DiscussionService, 'appraise', side_effect=changed):
            result = self.engine.ensure_inline_comments(self.row['id'])
        self.assertEqual(result['status'], 'failed')
        self.assertNotEqual(result['item'].get('ai_appraisal'), FIVE)

    def test_parallel_public_comments_ai_comments_and_reader_flags_do_not_overwrite(self):
        public = {'entries': [{'title':'公开报道', 'source':'原始媒体', 'url':'https://example.org/report', 'snippet':'来源自己的解读。'}]}
        for _ in range(8):
            barrier = threading.Barrier(3)
            def write_ai():
                barrier.wait(); self.store.save_appraisal(self.row['id'], FIVE)
            def write_public():
                barrier.wait(); self.store.save_commentary(self.row['id'], public)
            def write_flags():
                barrier.wait(); self.store.set_item_flags(self.row['id'], saved=True, read=True)
            with ThreadPoolExecutor(max_workers=3) as pool:
                jobs = [pool.submit(fn) for fn in (write_ai, write_public, write_flags)]
                for job in jobs: job.result(timeout=4)
            saved = self.store.get_item(self.row['id'])
            self.assertEqual(saved['ai_appraisal'], FIVE)
            self.assertEqual(saved['commentary'], public)
            self.assertTrue(saved['saved']); self.assertTrue(saved['read'])

    def test_both_provider_regeneration_requires_five_distinct_and_failed_ledger(self):
        for provider in ('openai', 'deepseek'):
            with self.subTest(provider=provider), route.environment(provider) as (store, engine, row, request):
                with patch.object(route, 'APPRAISAL', FIVE):
                    self.assertEqual(DiscussionService(store).appraise(row), FIVE)
                for bad in (COMMENTS[0], '\n\n'.join(f'{i}. {COMMENTS[0]}' for i in range(1, 6))):
                    with patch.object(route, 'APPRAISAL', bad), self.assertRaises(ai.AIError):
                        DiscussionService(store).appraise(row)
                with store._db() as db:
                    self.assertEqual([r[0] for r in db.execute('SELECT status FROM ai_calls')], ['completed','failed_or_unknown','failed_or_unknown'])


if __name__ == '__main__': unittest.main()
