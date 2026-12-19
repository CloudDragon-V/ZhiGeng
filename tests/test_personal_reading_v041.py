"""Exercise the current wire contract and the local article switch, without AI or DNS."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from test_appraisal_style_v014 import APPRAISAL
from test_clean_article_v041 import PROMO, NOTES
from test_digest_generation_v026 import DIGEST
from test_translation_v034 import response
from zhigeng import ai
from zhigeng.appraisal import appraisal_entries
from zhigeng.article_content import extract_article_html
from zhigeng.brief_presentation import display_summary
from zhigeng.engine import Engine
from zhigeng.impact import valid_impact
from zhigeng.reader_view import ArticleReaderDialog
from zhigeng.reading_policy import needs_ai_summary, source_length
from zhigeng.store import Store, now_iso


SCORES = dict(event=0, reading=5, event_reason="古代粮仓的盘点不会改变今天的课程安排。",
              reading_reason="账本中混用单位的例子，能帮你重新检查自己的数据清洗步骤。")


def article(size):
    return ("交接粮食需要把结余、库区和量器登记完整，后人才能核对前后的记录。" * 50)[:size]


class PersonalReading(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root)
        self.engine = Engine(self.store)
        self.enterContext(patch("zhigeng.credentials.get_secret", return_value="fixture"))
        self.request = self.enterContext(patch("zhigeng.ai._request_json"))

    def test_same_request_for_five_comments_scores_and_only_needed_summaries(self):
        for provider in ("openai", "deepseek"):
            self.store.save_settings({"ai_enabled": True, "profile": "正在学数据清洗", "ai_provider": provider})
            for size in (999, 1000, 1001):
                with self.subTest(provider=provider, size=size):
                    raw = "\n".join((PROMO, article(size), NOTES))
                    iid = self.engine.import_article("粮仓交接" + provider, "", raw)
                    self.request.reset_mock()
                    reply = dict(id=iid, appraisal=APPRAISAL, impact=SCORES)
                    if size > 1000:
                        reply["summary"] = DIGEST
                    self.request.return_value = response({"items": [reply]}, provider)
                    result = self.engine.prepare_import_comments(iid)
                    self.assertEqual(result["status"], "ready")
                    self.request.assert_called_once()
                    body = self.request.call_args.args[1]
                    data = json.loads(body["input"] if provider == "openai" else body["messages"][1]["content"])
                    self.assertIn("数据清洗", data["profile"])
                    self.assertEqual(data["articles"][0]["summary"], article(size))
                    schema = (body["text"]["format"]["schema"] if provider == "openai"
                              else json.loads(body["messages"][0]["content"].split("（由程序再次校验）：")[-1]))
                    fields = set(schema["properties"]["items"]["items"]["required"])
                    self.assertEqual(fields, {"id", "appraisal", "impact"} | ({"summary"} if size > 1000 else set()))
                    stored = self.store.get_item(iid)
                    self.assertEqual(source_length(stored), size)
                    self.assertEqual(needs_ai_summary(stored), size > 1000)
                    self.assertEqual(display_summary(stored), DIGEST if size > 1000 else article(size))
                    self.assertEqual(stored["ai_impact"], SCORES)
                    self.assertEqual(len(appraisal_entries(stored["ai_appraisal"])), 5)
                    self.assertNotIn("ai_quality", stored)
                    self.assertNotIn("ai_attention", stored)
                    self.assertEqual(Store(self.root).get_item(iid)["ai_impact"], SCORES)

    def test_missing_or_invalid_scores_never_receive_fake_zeros(self):
        item = dict(id="x", title="量器", article_content=article(200))
        for value in (None, {}, dict(SCORES, reading=-1), dict(SCORES, event=6),
                      dict(SCORES, reading=1.5), dict(SCORES, event=False),
                      dict(SCORES, reading_reason=" "), dict(SCORES, event_reason="<img>")):
            with self.subTest(value=value):
                self.assertIsNone(valid_impact(value))
                reply = dict(id="x", appraisal=APPRAISAL, impact=value)
                self.request.return_value = response({"items": [reply]}, "openai")
                with self.assertRaisesRegex(ai.AIError, "影响"):
                    ai.curate([item], "档案", "gpt-test", "fixture")
        self.assertEqual(valid_impact(SCORES), SCORES)

    def test_source_revision_invalidates_old_impact(self):
        item = dict(id="one", title="账本", fetched_at=now_iso(), summary=article(250), ai_impact=SCORES)
        self.store.put_items([item])
        self.store.update_article_content("one", {"article_content": article(1200)}, supplement=True)
        self.assertNotIn("ai_impact", self.store.get_item("one"))

    def test_no_extra_request_or_grading_and_comments_do_not_enter_article(self):
        self.app = QApplication.instance() or QApplication([])
        item = dict(id="sample", title="粮仓", article_content=article(1200), ai_appraisal=APPRAISAL,
                    ai_summary=DIGEST + "\n来源正文\n" + PROMO + "\n" + article(1200), ai_impact=SCORES)
        dialog = ArticleReaderDialog(item, lambda *a: None)
        try:
            self.assertTrue(dialog.impact_button.details.isHidden())
            dialog.impact_button.click()
            self.assertIn(SCORES["event_reason"], dialog.impact_button.details.text())
            self.assertIn(SCORES["reading_reason"], dialog.impact_button.details.text())
            self.assertEqual(dialog.browser.toPlainText(), "本篇简报\n" + DIGEST + "\n展开全文  ›")
            dialog.source_action.trigger()
            self.assertIn(article(1200), dialog.browser.toPlainText())
            self.assertNotIn(DIGEST, dialog.browser.toPlainText())
            dialog.show_content(dict(item, ai_impact=None))
            self.assertTrue(dialog.impact_button.isHidden())
            self.assertTrue(dialog.impact_button.details.isHidden())
            self.request.assert_not_called()
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_article_tables_keep_cells_but_author_card_is_removed(self):
        html = ("<article><div class='author-bio'>合作咨询请来电</div><p>" + article(300)
                + "</p><table><tr><th>仓号</th><th>结余</th></tr>"
                + "<tr><td>甲</td><td>120 担</td></tr></table></article>")
        body, _ = extract_article_html(html)
        self.assertIn("仓号 ｜ 结余\n甲 ｜ 120 担", body)
        self.assertNotIn("合作咨询", body)
