"""Remaining reader/error contracts after the retired modal moved to sidebar."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from unittest.mock import Mock
from PySide6.QtWidgets import QApplication
from zhigeng.ai import AIError
from zhigeng.assistant_panel import _safe_panel_error
from zhigeng.reader_view import ArticleReaderDialog


class DiscussionEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reader_keeps_chat_action_and_comments_separate_from_source(self):
        source = '\n'.join(f'记录{i}：材料说明应用配置方法、系统支持范围和接口调用流程，读者可以复查每一步返回结果。' for i in range(30))
        item = dict(id='reader-entry', title='应用配置', ai_summary='公告列出支持的设备范围和应用接口。开发者通过配置文件声明所需权限，再使用演示工程核对连接状态和返回结果。',
                    ai_appraisal='保存运行参数和设备型号，能缩短重现故障时的排查过程。', source_content=source)
        reader = ArticleReaderDialog(item, Mock())
        try:
            called = Mock()
            reader.chat_requested.connect(called)
            next(action for action in reader.more_button.menu().actions() if action.text() == '与 AI 聊聊').trigger()
            called.assert_called_once()
            self.assertNotIn('保存运行参数', reader.browser.toPlainText())
            reader.set_comments_expanded(True)
            self.assertIn('保存运行参数', reader.comments_panel.browser.toPlainText())
            reader.set_comments_expanded(False)
            reader.source_button.click()
            self.assertIn('记录29', reader.browser.toPlainText())
        finally:
            reader.deleteLater()
            self.app.processEvents()

    def test_safe_actionable_errors_remain_specific(self):
        message = '这条简报只有标题，请先补全摘要或正文再生成评议'
        self.assertEqual(_safe_panel_error(AIError(message)), message)
        self.assertIn('DeepSeek API Key', _safe_panel_error(AIError('请先保存 DeepSeek API Key')))
        self.assertNotIn('sk-private', _safe_panel_error(AIError('请先保存 DeepSeek API Key sk-private')))


if __name__ == '__main__':
    unittest.main()
