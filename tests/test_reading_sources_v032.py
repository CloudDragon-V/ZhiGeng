"""Reading interests use the normal source, delivery, and settings paths."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zhigeng import ai
from zhigeng.article_content import needs_article_content
from zhigeng.assistant_actions import AssistantActionExecutor
from zhigeng.assistant_service import CHANGE_FIELDS, validate_actions
from zhigeng.engine import Engine, classify_local, select_items
from zhigeng.sources import parse_rss, build_item, canonical_url
from zhigeng.store import (Store, DEFAULT_SOURCES, READING_LABELS, READING_SOURCES,
                           READING_SOURCES_KEY, SHANGHAI, now_iso, reading_group)


def days_ago(days):
    return (datetime.now(SHANGHAI) - timedelta(days=days)).isoformat()


def article(group, days=1, title="The music room", size=18, full=True):
    source = next(s for s in READING_SOURCES if s["reading"] == group)
    text = "The orchestra was tuning up as the rain fell over the hills. " * size
    field = "content" if full else "description"
    xml = (f"<rss><channel><item><title>{title}</title><link>https://example.com/{group}</link>"
           f"<{field}>{text}</{field}></item></channel></rss>")
    row = parse_rss(xml.encode(), dict(source, id=310 if group == "english" else 311))[0]
    return dict(row, published_at=days_ago(days))


class ReadingSources(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root)
        self.settings = self.store.get_settings()

    def test_one_time_upgrade_no_resubscribe_or_profile_change(self):
        with self.store._db() as db:
            db.execute("DELETE FROM sources WHERE json_extract(data,'$.reading') IS NOT NULL AND json_extract(data,'$.added') IS NULL")
            db.execute("DELETE FROM ui_state WHERE key=?", (READING_SOURCES_KEY,))
            db.execute("UPDATE settings SET data=json_remove(data,'$.prefer_english','$.prefer_stories')")
        old = READING_SOURCES[0]
        custom = self.store.upsert_source(dict(old, enabled=False, name="原订阅", url=old["url"].rstrip("/")))
        before = self.store.list_sources()
        upgraded = Store(self.root)
        self.assertEqual(upgraded.get_settings(), self.settings)
        rows = upgraded.list_sources()
        self.assertEqual(rows[:len(before)], before)
        self.assertEqual(len(rows), len(DEFAULT_SOURCES))
        self.assertEqual(len(upgraded.get_ui_state(READING_SOURCES_KEY)["added_ids"]), len(READING_SOURCES)-1)
        self.assertEqual(len({canonical_url(s["url"]).rstrip("/") for s in rows}), len(rows))
        self.assertEqual(reading_group(rows[len(before)-1]), "english")
        upgraded.delete_source(custom)
        self.assertEqual(len(Store(self.root).list_sources()), len(rows)-1)

    def test_new_and_renamed_feeds_keep_regular_categories(self):
        sources = self.store.list_sources()
        ordered = list(Engine._feed_order(sources, self.settings))
        self.assertCountEqual(ordered, sources)
        self.assertTrue(set(READING_LABELS) <= {s.get("reading") for s in ordered[:16]})
        for key in READING_LABELS:
            row = article(key)
            self.assertEqual(row["reading"], key)
            self.assertEqual(classify_local(row), (row["source_category"], READING_LABELS[key]))
            self.assertEqual(ai.prepare_articles([row])[0]["reading"], key)
        self.assertTrue(ai.prepare_articles([article("stories", size=150)])[0]["source_text_truncated"])
        self.assertIn("不剧透", ai.INSTRUCTIONS)
        self.assertIn("英文短语", ai.INSTRUCTIONS)
        self.assertEqual(reading_group(dict(READING_SOURCES[0], url="https://example.com/rss")), "")

    def test_ten_includes_both_interests_but_respects_disabled_priority_and_blocks(self):
        titles = ["春运铁路线路调整公告", "圆桌会议讨论就业问题", "住房贷款数据公布", "农场种子保育计划",
                  "丝路文物首次展出", "南极考察队记录海底声音", "小镇影展揭幕", "登山队改变路线",
                  "社区食堂延长营业时间", "古代铜镜图录编成", "无人驾驶出租车试点", "儿童图书馆征集绘本"]
        topics = ["时事", "个人发展", "生活见闻", "兴趣探索"]
        rows = [build_item(dict(DEFAULT_SOURCES[0], id=i, category=topics[i % 4]), title,
                           f"https://example.org/{i}", "火车开通后，多地到达时间缩短，乘客们从车窗就能看见大海。" * 6, now_iso())
                for i, title in enumerate(titles)]
        rows.extend([article("english", 40, "How idioms travel"), article("stories", 100)])
        for key in READING_LABELS:
            self.assertEqual(len(select_items([article(key, 130)], self.settings, [])), 0)
        def selected(**flags):
            picked = select_items(rows, dict(self.settings, **flags), [])
            self.assertEqual(len(picked), 10)
            return [x["reading"] for x in picked if x.get("reading")]
        self.assertCountEqual(selected(), ["english", "stories"])
        self.assertEqual(selected(prefer_english=False), ["stories"])
        self.assertEqual(selected(blocked_terms=["music room"]), ["english"])
        self.assertEqual(selected(prefer_english=False, prefer_stories=False), [])
        self.assertFalse(select_items([dict(rows[0], published_at=days_ago(16))], self.settings, []))

    def test_short_introduction_requires_page_before_delivery(self):
        row = article("stories", full=False, size=7)
        self.assertTrue(needs_article_content(row))
        worker = Engine(self.store)
        self.assertEqual(worker._readable_parts(row), [])
        full = dict(row, article_content="On a busy morning, the passenger spotted a fox on the platform. " * 25)
        self.assertFalse(needs_article_content(full))
        self.assertEqual(worker._readable_parts(full), [full])
        self.assertEqual(worker._readable_parts(dict(row, article_content="Too short.")), [])

    def test_filters_survive_ai_categories_and_no_repeat_in_later_scheduled_issues(self):
        rows = [dict(article(key), ai_category="时事") for key in READING_LABELS]
        self.store.put_items(rows)
        self.store.save_digest(dict(id="issue", created_at=days_ago(12), item_ids=[r["id"] for r in rows]))
        for row in rows:
            self.assertEqual(self.store.brief_page(category=READING_LABELS[row["reading"]])[1], [row["id"]])
        self.assertEqual(self.store.count_brief_items("时事"), 2)
        self.assertTrue({r["id"] for r in rows} <= Engine(self.store)._history(False)[1])

    def test_assistant_can_only_toggle_the_named_interest_and_undo(self):
        context = dict(settings=self.settings)
        change = dict(type="update_preferences", page=None, category=None, target_id=None,
                      changes=dict.fromkeys(CHANGE_FIELDS) | {"prefer_stories": False})
        for message in ("关闭英语阅读优先", "怎么关闭小说优先", "不要关闭小说优先", "多看小说"):
            with self.assertRaises(ai.AIError):
                validate_actions([change], message, context)
        actions = validate_actions([change], "以后少推小说和故事", context)
        executor = AssistantActionExecutor(self.store)
        result = executor.apply(actions, context)
        self.assertFalse(self.store.get_settings()["prefer_stories"])
        self.assertTrue(self.store.get_settings()["prefer_english"])
        executor.undo(result["undo"])
        self.assertEqual(self.store.get_settings(), self.settings)
        with self.assertRaises(ValueError):
            self.store.save_settings({"prefer_english": "false"})

    def test_preference_controls_and_source_filters_in_small_window(self):
        from PySide6.QtWidgets import QApplication
        from zhigeng.ui import MainWindow
        app = QApplication.instance() or QApplication([])
        self.enterContext(patch("zhigeng.ui.get_secret", return_value=""))
        self.enterContext(patch("zhigeng.ui.set_autostart"))
        w = MainWindow(self.store, Engine(self.store), auto_start=False)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.hide)
        self.addCleanup(w.tray.hide)
        self.addCleanup(w.timer.stop)
        w.resize(700, 560)
        w.show()
        w.set_feed_tools_visible(True)
        app.processEvents()
        for b in w.category_group.buttons():
            self.assertTrue(b.isVisible())
            self.assertEqual(b.visibleRegion().boundingRect().width(), b.width())
        w.navigate(2)
        for key, label in READING_LABELS.items():
            w.source_category.setCurrentText(label)
            count = sum(reading_group(s) == key for s in self.store.list_sources())
            self.assertIn(f"符合筛选 {count} 个", w.source_count.text())
        w.navigate(3)
        app.processEvents()
        w.reading_checks["prefer_english"].click()
        self.assertTrue(w.save_preferences(show_message=False))
        self.assertEqual(Store(self.root).get_settings(), dict(self.settings, prefer_english=False))
