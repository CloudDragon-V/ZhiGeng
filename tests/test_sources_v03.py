import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zhigeng.sources import BILIBILI_POPULAR, SourceError, fetch_source
from zhigeng.store import DEFAULT_SOURCES, Store


class FreeSourceTests(unittest.TestCase):
    def setUp(self):
        self.source = {"id": 5, "name": "B站热门", "kind": "bilibili", "url": BILIBILI_POPULAR, "category": "兴趣探索"}

    def test_bilibili_uses_real_video_id_owner_and_description(self):
        response = {"code": 0, "data": {"list": [{"title": "<b>视频标题</b>", "bvid": "BV15Q1WzRENh", "aid": 117687187479259, "pubdate": 1795773600, "desc": "这是UP主提供的视频简介", "owner": {"name": "测试UP主"}}]}}
        with patch("zhigeng.sources.fetch_bytes", return_value=json.dumps(response).encode()) as fetch:
            items = fetch_source(self.source)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://www.bilibili.com/video/BV15Q1WzRENh")
        self.assertEqual(items[0]["author"], "测试UP主")
        self.assertEqual(items[0]["content_scope"], "video_description")
        self.assertEqual(items[0]["platform_id"], "117687187479259")
        self.assertNotIn("Authorization", fetch.call_args.args[1])

    def test_remote_error_is_not_an_empty_success(self):
        with patch("zhigeng.sources.fetch_bytes", return_value=b'{"code": -352}'):
            with self.assertRaises(SourceError):
                fetch_source(self.source)

    def test_bad_video_links_are_not_imported(self):
        response = {"code": 0, "data": {"list": [{"title": "错误地址", "bvid": "../evil"}, None]}}
        with patch("zhigeng.sources.fetch_bytes", return_value=json.dumps(response).encode()):
            self.assertEqual(fetch_source(self.source), [])

    def test_unknown_bilibili_route_never_fetches(self):
        with patch("zhigeng.sources.fetch_bytes") as fetch:
            with self.assertRaises(SourceError):
                fetch_source(dict(self.source, url="https://example.org/redirect"))
            fetch.assert_not_called()

    def test_new_profile_starts_with_api_and_distinct_free_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            self.assertTrue(store.get_settings()["ai_enabled"])
            self.assertEqual(len(store.list_sources()), len(DEFAULT_SOURCES))
            self.assertEqual(len({(s['kind'],s['url']) for s in DEFAULT_SOURCES}), len(DEFAULT_SOURCES))
            self.assertEqual({s["kind"] for s in store.list_sources()}, {"rss", "bilibili", "github"})
            self.assertGreater(store.upsert_source(self.source), 0)


if __name__ == "__main__":
    unittest.main()
