import json
import unittest
from unittest.mock import patch

from zhigeng import ai


def item(i, size, category="时事", **extras):
    return {"id": str(i), "title": "测试文章" + str(i), "summary": "源" * size, "category": category, "content_scope": "source_summary", **extras}


class ReadingDepthTests(unittest.TestCase):
    def test_obvious_image_audio_models_rejected_before_network(self):
        for model in ("chatgpt-image-latest", "gpt-image-1", "dall-e-3", "text-embedding-3-large", "gpt-4o-audio-preview", "whisper-1"):
            self.assertFalse(ai.is_text_model_candidate(model))
            with patch("zhigeng.ai._request_json") as network, self.assertRaises(ai.AIError):
                ai.curate([item(1, 30)], "档案", model, "synthetic-key")
            network.assert_not_called()
        self.assertTrue(ai.is_text_model_candidate("ft:gpt-new:org:custom"))

    def test_batch_applies_current_minimum_and_keeps_long_sources(self):
        batch = [item(i, 2400, "个人发展" if i < 3 else "时事") for i in range(8)]
        prepared = ai.prepare_articles(batch)
        self.assertEqual({row["reading_depth"] for row in prepared}, {"详读"})
        self.assertTrue(all("150—450" in row["length_hint"] for row in prepared))
        detailed = [row for row in prepared if row["reading_depth"] == "详读"]
        self.assertEqual({row["category"] for row in detailed}, {"个人发展", "时事"})
        self.assertEqual(len(prepared[0]["summary"]), 2400)
        self.assertEqual(batch[0]["summary"], "源" * 2400)

    def test_sparse_or_video_material_keeps_scope_and_evidence_limits(self):
        prepared = ai.prepare_articles([item(1, 100), item(2, 2000, content_scope="video_description"), item(3, 0, content_scope="title_only")])
        self.assertEqual([row["content_scope"] for row in prepared], ["source_summary", "video_description", "title_only"])
        self.assertEqual([len(row["summary"]) for row in prepared], [100, 2000, 0])
        self.assertIn("不声称已经观看视频", ai.INSTRUCTIONS)
        self.assertIn("不得补造事件事实", ai.INSTRUCTIONS)

    def test_rss_full_content_is_preferred_and_bounded(self):
        prepared = ai.prepare_articles([item(1, 20, source_content="正" * 14000)])
        self.assertEqual(prepared[0]["reading_depth"], "详读")
        self.assertEqual(prepared[0]["summary"], "正" * 12000)
        self.assertTrue(prepared[0]["source_text_truncated"])

    def test_recovered_article_is_used_when_feed_only_had_title(self):
        recovered = item(1, 0, article_content="真实文章材料。" * 200, content_scope="title_only")
        prepared = ai.prepare_articles([recovered])
        self.assertEqual(prepared[0]["summary"], recovered["article_content"])
        self.assertEqual(prepared[0]["reading_depth"], "详读")
        self.assertEqual(recovered["content_scope"], "title_only")




if __name__ == "__main__":
    unittest.main()
