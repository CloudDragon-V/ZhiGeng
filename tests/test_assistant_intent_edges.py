"""Negative clauses, state direction and ambiguous names in secretary commands."""
from copy import deepcopy
import unittest

from zhigeng.ai import AIError
from zhigeng.assistant_service import CHANGE_FIELDS, validate_actions
from zhigeng.store import DEFAULT_SETTINGS


def raw_action(kind, target=None, **changes):
    return {"type": kind, "target_id": target,
            "changes": dict.fromkeys(CHANGE_FIELDS) | changes if changes else None,
            "page": None, "category": None}


class AssistantIntentEdgesTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "settings": deepcopy(DEFAULT_SETTINGS),
            "selected_article": {"id": "siri-item", "title": "Siri开发者预览", "read": False},
            "items": [{"id": "siri-item", "title": "Siri开发者预览", "read": False},
                      {"id": "python-item", "title": "Python数据处理技巧", "read": False}],
            "sources": [{"id": "2", "name": "BBC 中文 · 新闻与背景", "enabled": True},
                        {"id": "5", "name": "B站 · 热门视频", "enabled": True}],
        }

    def rejected(self, message, action):
        with self.assertRaises(AIError):
            validate_actions([action], message, self.context)

    def test_negative_named_source_cannot_borrow_verb_from_another_source(self):
        self.rejected("不要关闭BBC，暂停B站", raw_action("set_source_enabled", "2", enabled=False))
        self.assertEqual(validate_actions([raw_action("set_source_enabled", "5", enabled=False)],
                                         "不要关闭BBC，暂停B站", self.context)[0]["target_id"], "5")

    def test_negative_named_article_cannot_borrow_collect_from_another_article(self):
        self.rejected("收藏Siri开发者预览，不要收藏Python数据处理技巧",
                      raw_action("set_item_state", "python-item", saved=True))
        self.assertEqual(validate_actions([raw_action("set_item_state", "siri-item", saved=True)],
                                         "收藏Siri开发者预览，不要收藏Python数据处理技巧", self.context)[0]["target_id"], "siri-item")

    def test_undo_delete_cannot_be_interpreted_as_delete(self):
        self.rejected("撤销删除这篇", raw_action("set_item_state", "siri-item", dismissed=True))
        self.assertFalse(validate_actions([raw_action("set_item_state", "siri-item", dismissed=False)],
                                         "撤销删除这篇", self.context)[0]["changes"]["dismissed"])

    def test_read_negative_cannot_be_interpreted_as_read(self):
        self.rejected("这篇还没读过，标为未读", raw_action("set_item_state", "siri-item", read=True))
        self.assertFalse(validate_actions([raw_action("set_item_state", "siri-item", read=False)],
                                         "这篇还没读过，标为未读", self.context)[0]["changes"]["read"])

    def test_cancel_read_mark_is_a_request_to_mark_unread(self):
        self.rejected("取消这篇的已读标记", raw_action("set_item_state", "siri-item", read=True))
        self.assertFalse(validate_actions([raw_action("set_item_state", "siri-item", read=False)],
                                         "取消这篇的已读标记", self.context)[0]["changes"]["read"])

    def test_plain_negative_collect_is_not_a_collect_instruction(self):
        self.rejected("不收藏这篇", raw_action("set_item_state", "siri-item", saved=True))

    def test_dislike_cannot_match_positive_like_substring(self):
        self.rejected("不喜欢这篇", raw_action("set_item_state", "siri-item", feedback="useful"))
        self.assertEqual(validate_actions([raw_action("set_item_state", "siri-item", feedback="less")],
                                         "不喜欢这篇", self.context)[0]["changes"]["feedback"], "less")

    def test_negative_reduce_recommendation_is_not_less_feedback(self):
        self.rejected("我喜欢这篇，不要少推它", raw_action("set_item_state", "siri-item", feedback="less"))

    def test_ambiguous_source_brand_needs_an_exact_target(self):
        self.context["sources"].append({"id": "8", "name": "BBC 中文 · 国际新闻", "enabled": True})
        for target in ("2", "8"):
            with self.subTest(target=target):
                self.rejected("暂停BBC", raw_action("set_source_enabled", target, enabled=False))
        self.assertEqual(validate_actions([raw_action("set_source_enabled", "8", enabled=False)],
                                         "暂停BBC 中文 · 国际新闻", self.context)[0]["target_id"], "8")

    def test_ambiguous_article_product_fragment_needs_an_exact_target(self):
        self.context["selected_article"] = None
        self.context["items"].append({"id": "siri-privacy", "title": "Siri隐私权限说明"})
        for target in ("siri-item", "siri-privacy"):
            with self.subTest(target=target):
                self.rejected("收藏Siri", raw_action("set_item_state", target, saved=True))

    def test_future_summary_detail_is_a_global_preference_request(self):
        self.context["selected_article"] = None
        result = validate_actions([raw_action("update_preferences", profile="未来简报摘要写得详细一些，保留原有兴趣。")],
                                  "以后摘要写详细一点", self.context)
        self.assertEqual(result[0]["type"], "update_preferences")

    def test_single_article_summary_request_does_not_authorize_global_preferences(self):
        self.rejected("把这篇总结详细一点", raw_action("update_preferences", profile="以后所有摘要都详细"))
        self.rejected("把这篇摘要写详细一点", raw_action("update_preferences", profile="以后所有摘要都详细"))

    def test_undo_cannot_be_mixed_with_other_actions(self):
        with self.assertRaises(AIError):
            validate_actions([raw_action("undo_last"), raw_action("update_schedule", evening_time="21:00")],
                             "撤销刚才的操作，再把晚报改到21点", self.context)

    def test_global_schedule_does_not_require_selected_article(self):
        self.context["selected_article"] = None
        result = validate_actions([raw_action("update_schedule", evening_time="21:00")],
                                  "帮我把晚报改到21点", self.context)
        self.assertEqual(result[0]["changes"], {"evening_time": "21:00"})


if __name__ == "__main__":
    unittest.main()
