"""Source compatibility and the current thousand-character generation policy."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_appraisal_style_v014 import IMPACT
from zhigeng import ai, reading_policy
from zhigeng.brief_presentation import display_summary
from zhigeng.engine import Engine
from zhigeng.reading_policy import direct_source_text, source_length, needs_ai_summary, brief_length, has_complete_brief
from zhigeng.store import Store, now_iso


def body(count):
    text = '研究团队公布实验记录，测试数据来自公开样本，实验环境保持一致，结果同时列出了误差和耗时。'
    return (text * (count // len(text) + 1))[:count]


def item(count=900, **extra):
    row = dict(id='policy', title='样本与实验记录', summary='旧的来源摘要',
               article_content=body(count), ai_summary='这是以前保存的简短AI摘要。',
               fetched_at=now_iso(), content_scope='user_import', url='')
    row.update(extra)
    return row


def expanded():
    return '\n'.join(f'第{i}项阅读分析。观测记录使实验条件能够被下一位研究者复现，读者可以区分设备变化、抽样方式和计算步骤带来的差异。理解公开材料时，还需要把测量对象、记录时间和评价尺度放在一起。这里讨论的是比较结果的方法，不增加原报道没有提供的样本数据。' for i in range(1, 12))


class ReadingPolicyTests(unittest.TestCase):
    def test_cached_source_policy_invalidates_on_text_or_metadata_changes(self):
        row = item(900)
        reading_policy._policy.cache_clear()
        with patch.object(reading_policy, 'source_material', wraps=reading_policy.source_material) as cleaned:
            for _ in range(30):
                self.assertFalse(needs_ai_summary(dict(row, ai_appraisal='评论变更')))
                self.assertEqual(direct_source_text(row), row['article_content'])
            self.assertEqual(cleaned.call_count, 1)
            row['article_content'] = body(1001)
            self.assertTrue(needs_ai_summary(row)); self.assertEqual(cleaned.call_count, 2)
            row['title'] = '变更后的标题'
            self.assertEqual(direct_source_text(row), ''); self.assertEqual(cleaned.call_count, 3)

    def test_threshold_uses_clean_body_only_excluding_whitespace(self):
        for count in (999, 1000, 1001):
            row = item(count, article_content=body(count) + '\n  \n' + '<img src="https://example.org/logo.png">')
            self.assertEqual(source_length(row), count)
            self.assertEqual(bool(direct_source_text(row)), count <= 1000)
            self.assertEqual(needs_ai_summary(row), count > 1000)
            self.assertEqual(has_complete_brief(body(count)), count >= 1000)
        self.assertFalse(has_complete_brief(body(999) + '\n ' * 100))
        self.assertEqual(brief_length(body(1000) + '\n\n'), 1000)

    def test_legacy_full_source_stays_readable_even_with_a_prior_expansion(self):
        row = item(950, article_summary=body(100))
        self.assertEqual(display_summary(row), row['article_content'])
        self.assertEqual(display_summary(row, include_body=False), row['article_content'])
        row['ai_summary'] = expanded()
        self.assertTrue(has_complete_brief(row['ai_summary']))
        self.assertEqual(display_summary(row, include_body=False), row['article_content'])
        self.assertEqual(row['article_content'], body(950))

    def test_known_clipping_is_not_promoted_to_short_complete_article(self):
        for flag in ('source_text_truncated', 'source_content_trimmed'):
            row = item(600, **{flag: True})
            self.assertEqual(direct_source_text(row), '')
            row['article_content_scope'] = 'source_full_text'
            self.assertEqual(direct_source_text(row), row['article_content'])
        self.assertEqual(direct_source_text(item(600, article_content_scope='source_excerpt')), '')

    def test_title_reason_and_roundup_never_count_as_source(self):
        row = dict(id='x', title=body(80), reason=body(1200))
        self.assertEqual(direct_source_text(row), '')
        self.assertFalse(needs_ai_summary(row))
        row = item(900, title='第一件独立的重要新闻；第二件独立的重要新闻；第三件独立的重要新闻')
        self.assertEqual(direct_source_text(row), '')

    def test_short_and_long_sources_use_distinct_generation_contracts(self):
        for length in (100, 950, 1000, 1001, 1400):
            row = item(length)
            prepared = ai.prepare_articles([row])[0]
            self.assertEqual(prepared['summary_mode'], 'ai' if length > 1000 else 'original')
            self.assertEqual(prepared['source_characters'], length)
            value = dict(id=row['id'], summary=expanded()[:315], impact=IMPACT)
            result = ai.validate_result({'items': [value]}, [row], include_comments=False)[0]
            expected = value['summary'] if length > 1000 else row['article_content']
            self.assertEqual(result['summary'], expected)
            self.assertEqual(ai.edited_summary(value['summary'], row), (expected, True))
            if length <= 1000:
                continue
            for short in ('', body(119), body(701)):
                with self.assertRaises(ai.AIError):
                    ai.validate_result({'items': [dict(value, summary=short)]}, [row], include_comments=False)

    def test_manual_regeneration_includes_comments_and_opening_legacy_is_free(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory)); row = item(1000)
            store.put_items([row]); engine = Engine(store)
            with patch.object(engine, '_apply_ai', return_value=([row], 'mock')) as generate, \
                 patch('zhigeng.engine.fetch_article_content', side_effect=AssertionError('No source fetch')):
                result = engine.ensure_article_summary(row['id'])
                self.assertFalse(result['ai_attempted']); generate.assert_not_called()
                result = engine.ensure_article_summary(row['id'], force=True)
                self.assertTrue(result['ai_attempted']); generate.assert_called_once()
                self.assertTrue(generate.call_args.kwargs['generate_comments'])
            with self.assertRaises(ValueError):
                store.update_item_ai(row['id'], expanded(), '时事', edited=True, preserve_comments=True)
            stored = store.update_item_ai(row['id'], row['article_content'], '时事', edited=True, preserve_comments=True)
            self.assertEqual(stored['ai_summary'], row['article_content'])
            self.assertEqual(stored['article_content'], row['article_content'])
            self.assertEqual(stored['summary_edit_version'], 2)


if __name__ == '__main__': unittest.main()
