import gzip
from io import BytesIO
import unittest
from unittest.mock import patch

from zhigeng.sources import fetch_source, SourceError, MAX_BYTES


class CompressedSources(unittest.TestCase):
    def test_gzip_feed_and_bad_streams(self):
        feed = b'<rss><channel><item><title>Good report</title><link>https://example.org/news</link></item></channel></rss>'
        source = dict(kind="rss", id=1, name="News", category="时事", url="https://example.org/feed")
        compressed = gzip.compress(feed)
        with patch("zhigeng.sources.urlopen", return_value=BytesIO(compressed)):
            self.assertEqual(fetch_source(source)[0]["title"], "Good report")
        for data in (compressed[:-5], gzip.compress(b" " * (MAX_BYTES + 1))):
            with patch("zhigeng.sources.urlopen", return_value=BytesIO(data)), self.assertRaises(SourceError):
                fetch_source(source)
