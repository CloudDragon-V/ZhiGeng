"""Read a short original or a condensed long article with cached comments."""
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from zhigeng.brief_presentation import display_summary
from zhigeng.reading_policy import brief_length, reading_excerpt
import test_inline_comments_ui_v022 as fixtures

SHORT_SOURCE = '原始材料专属：测试平台把部分商品查询结果提前计算并保存在缓存中。用户发起相同请求时直接读取已保存结果，商品信息变化后重新计算。本材料仅供本地界面验收，没有提供具体提速比例、实验规模或成本数据。'
DIGEST = (
    '商品查询经常遇到相同的请求。平台把热门商品的查询结果提前算好，存在缓存里。下一位顾客打开同一件商品的页面，就可以直接读取上次的结果。每次复用都省去了一轮查询，换来的是后台持续检查这些数据的工作。\n'
    '库存、价格和优惠一旦改变，后台需要让旧结果及时失效。更新得太慢，顾客可能看到过期价格。更新得太勤，重新计算的工作又可能抵消复用带来的收益。开发者可以先统计重复出现的查询，再跟踪缓存命中次数、等待时间和商品变动后的更新耗时。\n'
    '这种安排适合需求集中、变化相对慢的页面。每位顾客看到的内容差异很大时，预先存下的结果很少能复用，后台的准备工作也就难以摊薄。'
)
LONG_SOURCE = '\n'.join([
    SHORT_SOURCE,
    '这条材料介绍了一种把计算移到请求之前的设计。平台预先整理可能被反复访问的商品查询结果，等用户真正发出请求时，再读取已有结果。改变发生在工作安排上：同一份计算结果可以服务多次访问，因此重复请求有机会减少等待。材料没有给出实验比例，阅读时可以先理解流程，再看这种安排适合什么任务。',
    '缓存可以理解为一张随时更新的工作便签。人们处理事情时，也会把经常查阅的电话号码、常用路线或资料目录放在容易拿到的位置。便签的价值来自重复使用；如果每次查询都不同，整理和保存这些结果反而需要额外工作。因此，这种技术首先要求平台理解哪些请求会重现、重现的频率有多高。',
    '商品查询还包含一个时间问题。价格、库存、优惠条件都可能改变，昨天可用的答案今天未必适用。平台需要决定缓存结果何时失效，以及新数据到达后如何通知相关结果重新计算。时间窗口越长，复用的机会可能越多；更新越频繁，结果越接近当前情况，同时也要投入更多计算和传输资源。',
    '这能联系到图书馆目录的工作方式。读者在书架间逐本寻找，与先查询已经编好的目录，是两种不同的工作分配。编目把检索准备集中到之前，阅读时只需找到对应入口；但新书入库、旧书下架，也要反映到目录里。这种类比帮助说明提前整理与持续维护之间的关系，并不是在陈述该系统的具体技术来源。',
    '从团队协作看，提前计算需要明确数据由谁更新、错误由谁发现、过期结果由谁清理。开发者只看到读取环节，可能会低估维护成本；运营人员只看到商品更新，也可能不知道哪些页面还保存着旧信息。把刷新规则和异常处理写进可观察的流程，才能让缓存成为稳定能力，而不是一份无人负责的旧副本。',
    '从使用体验看，等待时间会影响用户是否继续当前任务。页面迟迟没有回应时，人容易重复点击、回到列表或改用其他入口。提前准备常见答案，可以减少这些中断出现的机会。具体改善仍然要通过任务完成时间、重复操作次数和失败反馈来观察，材料本身没有提供这些测量结果，不能据此推算某个平台增加了多少收入。',
    '从资源使用看，预计算也像提前备菜。客人点单后上菜更快，厨房却要在开门前完成一部分工作，还要处理没有被点到的食材。计算系统面对的对应问题是：哪些结果值得提前准备，哪些结果可以在真正需要时再算。任务热度、结果体积和变化速度共同决定选择，无法只靠单一的响应时间作判断。',
    '把这条消息用于个人开发项目，可以先列出重复访问最频繁的页面和最昂贵的查询，再区分哪些结果可以保存、保存多久、更新由什么事件触发。小项目可以从一处明确的慢查询开始，记录实施前后的等待时间。这样得到的是可验证的改进线索，而不是看到一种技术名称就为全部功能增加相同的缓存层。',
    '进一步看，缓存也是把不均匀需求转换为可安排工作的办法。用户请求可能集中在某些时段，后台准备则可以分散进行。当系统可以提前知道哪些内容会被访问时，准备工作就有调度空间；当请求高度个性化或数据变化极快时，这个空间会缩小。决定价值的因素包括重复性、时效要求以及准备工作的成本。',
    '回到本条材料，能够确认的是平台尝试通过复用结果改变查询流程；值得理解的是计算发生的时间、结果有效期和责任分配之间的关系。读完以后，可以带着一个具体问题继续观察自己的工具：等待究竟来自重复计算、数据传输，还是必须实时完成的判断。先找到等待的来源，才能判断提前准备是否有帮助。'
])


class LongBriefReadingTests(unittest.TestCase):
    setUp = fixtures.InlineCommentTests.setUp
    tearDown = fixtures.InlineCommentTests.tearDown
    cards = fixtures.InlineCommentTests.cards
    settle = fixtures.InlineCommentTests.settle
    wait_for = fixtures.InlineCommentTests.wait_for
    replace_fixture = fixtures.InlineCommentTests.replace_fixture

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.dest = Path('artifacts/desktop-v034' + ('' if cls.app.platformName() == 'windows' else '-' + cls.app.platformName()))
        cls.dest.mkdir(parents=True, exist_ok=True)
        cls.evidence = []

    @classmethod
    def tearDownClass(cls):
        (cls.dest / 'long-brief-reading.json').write_text(json.dumps(dict(platform=cls.app.platformName(),
            body_characters=brief_length(DIGEST), source_characters=brief_length(LONG_SOURCE), checks=cls.evidence,
            live_model_calls=0, live_source_calls=0), ensure_ascii=False, indent=2), encoding='utf-8')

    def prepare_rows(self):
        self.store.save_settings({'ai_enabled': True})
        for row in self.rows:
            item = self.store.get_item(row['id'])
            item.update(title='提前计算如何改变等待 · 本地验收', summary=SHORT_SOURCE, article_content=LONG_SOURCE,
                article_content_scope='source_full_text', content_scope='user_import', ai_summary=DIGEST,
                summary_edit_status='ready', summary_edit_version=2, commentary={}, ai_comments_status='ready')
            self.replace_fixture(item)
        self.window.render_feed(); self.settle()
        self.assertTrue(150 <= brief_length(DIGEST) <= 450)
        self.assertGreater(brief_length(LONG_SOURCE), 1000)
        self.assertLess(brief_length(SHORT_SOURCE), 1000)

    def test_short_original_overrides_legacy_expansion_without_regenerating(self):
        self.prepare_rows()
        iid = self.cards()[0].property('articleId')
        item = self.store.get_item(iid)
        item.update(article_content=SHORT_SOURCE, ai_summary=LONG_SOURCE)
        self.replace_fixture(item)
        self.assertEqual(display_summary(item), SHORT_SOURCE)
        with patch.object(self.window, 'fetch_article_summary', side_effect=AssertionError('No AI migration')):
            self.window.open_article(iid); self.settle()
            reader = self.window._reader_dialog
            self.assertEqual(reader.browser.toPlainText(), SHORT_SOURCE)
            self.assertFalse(reader.source_action.isVisible())
            self.assertEqual(reader.commentary_button.text(), '评论 5')
            reader.back_button.click(); self.settle()
        self.assertEqual(self.store.get_item(iid)['ai_summary'], LONG_SOURCE)
        self.ai_calls.assert_not_called(); self.public_calls.assert_not_called()
        self.evidence.append('short_original_hides_legacy_expansion_without_mutating_cache')

    def test_long_digest_and_five_comments_open_without_requests(self):
        self.prepare_rows()
        card = self.cards()[0]; iid = card.property('articleId')
        self.assertEqual(display_summary(self.store.get_item(iid)), DIGEST)
        self.assertEqual(card.comment_button.text(), '评论 5')
        with patch.object(self.window, 'fetch_article_summary', side_effect=AssertionError('Opening must be cache-only')) as fetch:
            card.open_reader(); self.settle()
            reader = self.window._reader_dialog
            self.assertIn(DIGEST, reader.browser.toPlainText())
            self.assertNotIn('原始材料专属', reader.browser.toPlainText())
            self.assertEqual(reader.summary_button.text(), '重新整理')
            self.window.grab().save(str(self.dest / 'condensed-reader.png'))
            self.assertTrue(reader.source_action.isVisible())
            reader.source_action.trigger(); self.settle()
            self.assertIn(LONG_SOURCE, reader.browser.toPlainText())
            self.assertGreater(reader.browser.verticalScrollBar().maximum(), 300)
            reader.browser.verticalScrollBar().setValue(300)
            before = reader.browser.verticalScrollBar().value()
            reader.commentary_button.click(); self.app.processEvents()
            self.assertEqual(reader.comments_panel.count_label.text(), '5 条评论')
            self.assertIn(fixtures.OPINIONS.splitlines()[-1].split('. ', 1)[1], reader.comments_panel.browser.toPlainText())
            self.window.grab().save(str(self.dest / 'prepared-five-comments.png'))
            reader.comments_panel.close_button.click(); self.app.processEvents()
            self.assertLessEqual(abs(reader.browser.verticalScrollBar().value() - before), 2)
            reader.source_action.trigger(); self.settle()
            self.assertIn(DIGEST, reader.browser.toPlainText())
            self.assertNotIn('原始材料专属', reader.browser.toPlainText())
            reader.back_button.click(); self.settle()
            self.assertEqual(self.cards()[0].property('articleId'), iid)
            fetch.assert_not_called()
        self.ai_calls.assert_not_called(); self.public_calls.assert_not_called()
        self.assertFalse(self.window._inline_workers)
        self.evidence.append('full_body_five_cached_comments_source_toggle_and_return')

    def test_condensed_body_preserves_five_cards_at_all_themes_and_zoom(self):
        self.prepare_rows()
        for theme in ('desk', 'sky', 'stars', 'plain'):
            self.window.set_reading_theme(theme)
            for zoom in (70, 100, 130):
                self.window.set_reading_zoom(zoom); self.settle()
                metric = self.window.feed_metrics()
                self.assertGreaterEqual(metric['fully_visible'], 5, metric)
                self.assertTrue(all(row['content_height'] <= row['height'] for row in metric['cards']))
                self.assertLessEqual(self.cards()[0].summary_lines, 2)
                self.evidence.append(dict(theme=theme, zoom=zoom, fully_visible=metric['fully_visible']))
        self.window.set_reading_theme('desk'); self.window.set_reading_zoom(100); self.settle()
        self.window.grab().save(str(self.dest / 'five-condensed-brief-cards.png'))

    def test_reading_legacy_short_or_long_sources_does_not_generate(self):
        self.store.save_settings({'ai_enabled': True})
        iid = self.rows[0]['id']
        with patch.object(self.window, 'fetch_article_summary', side_effect=AssertionError('No paid history migration')) as fetch:
            for source in (SHORT_SOURCE, LONG_SOURCE):
                item = self.store.get_item(iid)
                item.update(article_content=source, content_scope='user_import', ai_summary='', ai_appraisal='')
                self.replace_fixture(item)
                self.window.open_article(iid); self.settle()
                reader = self.window._reader_dialog
                self.assertIn(reading_excerpt(source), reader.browser.toPlainText())
                if source == LONG_SOURCE:
                    self.assertNotIn(source, reader.browser.toPlainText())
                    reader.source_action.trigger()
                    self.assertIn(source, reader.browser.toPlainText())
                reader.back_button.click(); self.settle()
            fetch.assert_not_called()
        self.evidence.append('legacy_opening_never_generates')

    def test_import_waits_for_both_body_and_comments_and_failed_draft_stays_put(self):
        iid = self.rows[0]['id']
        item = self.store.get_item(iid)
        item.update(content=LONG_SOURCE, content_scope='user_import', summary=SHORT_SOURCE, ai_appraisal='')
        self.replace_fixture(item)
        entered, release = threading.Event(), threading.Event()
        self.releases.append(release)
        def prepare(key, **kwargs):
            entered.set(); release.wait(5)
            item = self.store.get_item(key)
            item.update(ai_summary=DIGEST, ai_appraisal=fixtures.OPINIONS, summary_edit_version=2)
            self.replace_fixture(item)
            return dict(item_id=key, item=item, status='ready', message='')
        self.store.set_item_flags(iid, saved=True)
        with patch.object(self.engine, 'prepare_import_comments', side_effect=prepare):
            self.window.prepare_import_comments(iid)
            self.wait_for(entered.is_set)
            self.assertEqual(self.window.stack.currentIndex(), 0)
            release.set(); self.wait_for(lambda: not self.window._inline_workers)
        self.assertEqual(self.window.stack.currentIndex(), 1)
        self.assertEqual(display_summary(self.store.get_item(iid)), DIGEST)
        self.window.navigate(0); self.settle()
        with patch.object(self.engine, 'prepare_import_comments', return_value=dict(item_id=iid, status='failed', message='正文与评论未完成')):
            self.window.prepare_import_comments(iid)
            self.wait_for(lambda: not self.window._inline_workers)
        self.assertEqual(self.window.stack.currentIndex(), 0)
        self.assertIn('未完成', self.window.statusBar().currentMessage())
        self.assertTrue(self.store.get_item(iid)['saved'])
        with patch.object(self.engine, 'prepare_import_comments', return_value=dict(item_id=iid, status='source_only', message='')):
            self.window.prepare_import_comments(iid)
            self.wait_for(lambda: not self.window._inline_workers)
        self.assertEqual(self.window.stack.currentIndex(), 1)
        self.evidence.append('import_waits_for_full_result_failure_retains_source_without_navigation')


if __name__ == '__main__': unittest.main()
