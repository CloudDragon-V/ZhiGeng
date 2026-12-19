"""Offline checks for source upgrades, reading preferences and first-wave selection."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from zhigeng.engine import Engine, SOURCE_WORKERS, select_items
from zhigeng.sources import canonical_url, parse_rss
from zhigeng.store import (ASSETS, CATEGORIES, DEFAULT_SOURCES, EXPANDED_SOURCES, EXPANDED_SOURCES_KEY,
                           READING_LABELS, SOURCE_EDITION, Store, now_iso, reading_group)


class SourceExpansion(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.home)

    def test_catalog_parity_and_real_parser(self):
        shared = ASSETS / "public_sources.json"
        self.assertEqual(shared.read_bytes(), (ASSETS.parent / "android/assets/public_sources.json").read_bytes())
        self.assertEqual(len(EXPANDED_SOURCES), 50)
        all_rows = self.store.list_sources()
        self.assertEqual(len(all_rows), len(DEFAULT_SOURCES))
        self.assertEqual(len({canonical_url(s["url"]).rstrip("/") for s in all_rows}), len(all_rows))
        for src in all_rows[-len(EXPANDED_SOURCES):]:
            self.assertTrue(src["enabled"] and src["url"].startswith("https://"))
            self.assertEqual(src["added"], SOURCE_EDITION)
            self.assertEqual(src["kind"], "rss")
            body = "The group published its project data in three formats for students. " * 12
            xml = f"<rss><channel><item><title>Data for students</title><link>/article</link><content>{body}</content></item></channel></rss>"
            item = parse_rss(xml.encode(), src)[0]
            self.assertEqual(item.get("reading"), src.get("reading"))
            self.assertEqual(item["source_id"], src["id"])
            self.assertEqual(item["content_scope"], "source_full_text")
            self.assertTrue(select_items([item], self.store.get_settings(), []))

    def test_upgrade_preserves_customized_disabled_and_removed_sources(self):
        with self.store._db() as db:
            db.execute("DELETE FROM ui_state WHERE key=?", (EXPANDED_SOURCES_KEY,))
            db.execute("DELETE FROM sources WHERE json_extract(data,'$.added')=?", (SOURCE_EDITION,))
        prior = self.store.list_sources()
        self.store.delete_source(prior[0]["id"])
        self.store.upsert_source(dict(prior[-1], enabled=False))
        sample = EXPANDED_SOURCES[0]
        own_url = sample["url"] + ("&" if "?" in sample["url"] else "?") + "utm_source=test"
        self.store.upsert_source(dict(kind="rss", name="我的原订阅", enabled=False, category="生活见闻",
                                      url=own_url))
        self.store.save_settings(dict(prefer_stories=False, profile="已保存的个人兴趣"))
        before, prefs = self.store.list_sources(), self.store.get_settings()
        upgraded = Store(self.home)
        rows = upgraded.list_sources()
        self.assertEqual(before, rows[:len(before)])
        self.assertEqual(prefs, upgraded.get_settings())
        added = rows[len(before):]
        self.assertEqual([s["url"] for s in added], [s["url"] for s in EXPANDED_SOURCES[1:]])
        self.assertEqual(upgraded.get_ui_state(EXPANDED_SOURCES_KEY)["added_ids"], [s["id"] for s in added])
        upgraded.delete_source(rows[-1]["id"])
        self.assertEqual(rows[:-1], Store(self.home).list_sources())

    def test_first_fetch_mixes_both_catalogs_then_uses_last_check(self):
        rows = self.store.list_sources()
        settings = self.store.get_settings()
        for row in rows:
            if not row.get("added"):
                row["last_checked"] = "2026-01-01T07:00:00+08:00"
        ordered = list(Engine._feed_order(rows, settings))
        self.assertEqual(ordered[0]["kind"], "github")
        self.assertCountEqual(rows, ordered)
        for new in (True, False):
            group = [s for s in ordered[1:SOURCE_WORKERS] if bool(s.get("added")) == new]
            self.assertEqual({reading_group(s) or s["category"] for s in group}, set(CATEGORIES) | set(READING_LABELS))
        for row in rows:
            if row.get("added"):
                row["last_checked"] = now_iso()
        self.assertFalse(any(s.get("added") for s in list(Engine._feed_order(rows, settings))[:SOURCE_WORKERS]))

    def test_renaming_keeps_reading_group_replacing_url_removes_it(self):
        story = next(s for s in self.store.list_sources() if s.get("added") and s.get("reading") == "stories")

        def edit(**changes):
            self.store.upsert_source(dict(story, **changes))
            return next(s for s in self.store.list_sources() if s["id"] == story["id"])

        self.assertEqual(reading_group(edit(name="小说专栏")), "stories")
        edited = edit(url="https://example.org/another/feed")
        self.assertNotIn("added", edited)
        self.assertNotIn("reading", edited)
        self.assertFalse(reading_group(edited))
