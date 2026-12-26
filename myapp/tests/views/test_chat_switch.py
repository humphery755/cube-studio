"""M9 知识库扩展能力开关单测：chat_switch_mixin 行为分支 + view_chat 接线（mock 依赖端点）。

验收口径：各开关独立生效；未配置所依赖后端时返回明确错误文案；安全命中拦截明示规则；
联网搜索结果拼入 {{search}} 占位；enabled_thinking 请求带推理开启参数且透传 reasoning_content。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from myapp.views.chat_switch_mixin import (
    ChatSwitchMixin,
    ChatSwitchNotConfigured,
    ChatSwitchServiceError,
)


class FakeChat:
    """模拟 Chat 模型行：只承载开关字段与 service_config。"""

    def __init__(self, service_config='{}', **switches):
        self.service_config = service_config
        self.enabled_upload_file = switches.get('enabled_upload_file', False)
        self.enabled_safety_detection = switches.get('enabled_safety_detection', False)
        self.enabled_ocr = switches.get('enabled_ocr', False)
        self.enabled_search = switches.get('enabled_search', False)
        self.enabled_thinking = switches.get('enabled_thinking', False)
        self.enable_asr = switches.get('enable_asr', False)


class ModelColumnsTest(unittest.TestCase):
    """模型列与迁移列一致（表单/API 暴露前提）。"""

    def test_chat_model_has_six_switch_columns(self):
        from myapp.models.model_chat import Chat
        for name in ('enabled_upload_file', 'enabled_safety_detection', 'enabled_ocr',
                     'enabled_search', 'enabled_thinking', 'enable_asr'):
            self.assertTrue(hasattr(Chat, name), 'Chat 缺少开关列 %s' % name)

    def test_chat_view_api_exposes_switch_columns(self):
        from myapp.views.view_chat import Chat_View_Api
        for name in ('enabled_upload_file', 'enabled_safety_detection', 'enabled_ocr',
                     'enabled_search', 'enabled_thinking', 'enable_asr'):
            self.assertIn(name, Chat_View_Api.list_columns)

    def test_switch_fieldset_exposed_in_form(self):
        from myapp.views.view_chat import Chat_View_Base
        fieldsets = Chat_View_Base.add_fieldsets
        switch_fields = []
        for _title, cfg in fieldsets:
            switch_fields.extend(cfg['fields'])
        for name in ('enabled_upload_file', 'enabled_safety_detection', 'enabled_ocr',
                     'enabled_search', 'enabled_thinking', 'enable_asr'):
            self.assertIn(name, switch_fields)


class SafetyScanTest(unittest.TestCase):
    def setUp(self):
        self.mixin = ChatSwitchMixin()

    def test_switch_off_passes_through(self):
        chat = FakeChat()
        status, msg = self.mixin.safety_scan(chat, '任意输入')
        self.assertEqual(status, 0)
        self.assertEqual(msg, '')

    def test_not_configured_raises_explicit_message(self):
        chat = FakeChat('{}', enabled_safety_detection=True)
        with self.assertRaises(ChatSwitchNotConfigured) as ctx:
            self.mixin.safety_scan(chat, '任意输入')
        self.assertIn('safety_url', str(ctx.exception))

    @mock.patch('myapp.views.chat_switch_mixin.requests.post')
    def test_violation_blocked_with_rule_names(self, mock_post):
        chat = FakeChat('{"safety_url":"http://gw/api/v1/safety-check"}', enabled_safety_detection=True)
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            'results': [{
                'index': 0, 'text': 'x', 'safe': False,
                'violations': [
                    {'check_type': 'input', 'scanner': 'prompt_injection', 'reason': 'r', 'score': 1.0},
                    {'check_type': 'input', 'scanner': 'ban_topics', 'reason': 'r', 'score': 0.9},
                ],
            }]
        }
        status, msg = self.mixin.safety_scan(chat, '问题输入')
        self.assertEqual(status, 1)
        self.assertIn('prompt_injection', msg)
        self.assertIn('ban_topics', msg)
        mock_post.assert_called_once()
        self.assertIn('safety-check', mock_post.call_args[0][0])

    @mock.patch('myapp.views.chat_switch_mixin.requests.post')
    def test_clean_text_passes(self, mock_post):
        chat = FakeChat('{"safety_url":"http://gw/api/v1/safety-check"}', enabled_safety_detection=True)
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            'results': [{'index': 0, 'text': 'x', 'safe': True, 'violations': []}]
        }
        status, msg = self.mixin.safety_scan(chat, '正常问题')
        self.assertEqual((status, msg), (0, ''))

    @mock.patch('myapp.views.chat_switch_mixin.requests.post')
    def test_gateway_down_raises_service_error(self, mock_post):
        import requests as _requests
        chat = FakeChat('{"safety_url":"http://gw/api/v1/safety-check"}', enabled_safety_detection=True)
        mock_post.side_effect = _requests.ConnectionError('refused')
        with self.assertRaises(ChatSwitchServiceError):
            self.mixin.safety_scan(chat, '问题')

    @mock.patch('myapp.views.chat_switch_mixin.requests.post')
    def test_gateway_non_200_raises_service_error(self, mock_post):
        import requests as _requests
        chat = FakeChat('{"safety_url":"http://gw/api/v1/safety-check"}', enabled_safety_detection=True)
        mock_post.return_value.status_code = 500
        mock_post.return_value.raise_for_status.side_effect = _requests.HTTPError('500 Server Error')
        with self.assertRaises(ChatSwitchServiceError):
            self.mixin.safety_scan(chat, '问题')


class ResolveSearchTest(unittest.TestCase):
    def setUp(self):
        self.mixin = ChatSwitchMixin()

    def test_switch_off_empty(self):
        chat = FakeChat()
        status, text = self.mixin.resolve_search(chat, 'q')
        self.assertEqual((status, text), (0, ''))

    def test_not_configured_raises_explicit_message(self):
        chat = FakeChat('{}', enabled_search=True)
        with self.assertRaises(ChatSwitchNotConfigured) as ctx:
            self.mixin.resolve_search(chat, 'q')
        self.assertIn('search_url', str(ctx.exception))

    @mock.patch('myapp.views.chat_switch_mixin.requests.get')
    def test_results_joined(self, mock_get):
        chat = FakeChat('{"search_url":"http://search/api"}', enabled_search=True)
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            'results': [
                {'title': '结果一', 'url': 'http://a', 'snippet': '摘要一'},
                {'title': '结果二', 'url': 'http://b', 'snippet': '摘要二'},
            ]
        }
        status, text = self.mixin.resolve_search(chat, 'q')
        self.assertEqual(status, 0)
        self.assertIn('结果一', text)
        self.assertIn('http://b', text)
        self.assertIn('摘要二', text)
        mock_get.assert_called_once()
        self.assertEqual(mock_get.call_args[1]['params']['q'], 'q')

    @mock.patch('myapp.views.chat_switch_mixin.requests.get')
    def test_empty_results_business_degradation(self, mock_get):
        chat = FakeChat('{"search_url":"http://search/api"}', enabled_search=True)
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {'results': []}
        status, text = self.mixin.resolve_search(chat, 'q')
        self.assertEqual((status, text), (0, ''))

    @mock.patch('myapp.views.chat_switch_mixin.requests.get')
    def test_search_down_raises_service_error(self, mock_get):
        import requests as _requests
        chat = FakeChat('{"search_url":"http://search/api"}', enabled_search=True)
        mock_get.side_effect = _requests.ConnectionError('refused')
        with self.assertRaises(ChatSwitchServiceError):
            self.mixin.resolve_search(chat, 'q')


class UploadDestinationTest(unittest.TestCase):
    def setUp(self):
        self.mixin = ChatSwitchMixin()

    def test_switch_off_uses_default(self):
        chat = FakeChat()
        status, url = self.mixin.upload_destination(chat)
        self.assertEqual((status, url), (0, ''))

    def test_not_configured_raises_explicit_message(self):
        chat = FakeChat('{}', enabled_upload_file=True)
        with self.assertRaises(ChatSwitchNotConfigured) as ctx:
            self.mixin.upload_destination(chat)
        self.assertIn('upload_url', str(ctx.exception))

    def test_configured_returns_url(self):
        chat = FakeChat('{"upload_url":"http://upload/api"}', enabled_upload_file=True)
        status, url = self.mixin.upload_destination(chat)
        self.assertEqual(status, 0)
        self.assertEqual(url, 'http://upload/api')


class ThinkingTest(unittest.TestCase):
    def setUp(self):
        self.mixin = ChatSwitchMixin()

    def test_enable_reasoning_adds_flag_when_on(self):
        chat = FakeChat('{}', enabled_thinking=True)
        data = self.mixin.enable_reasoning(chat, {'model': 'x'})
        self.assertTrue(data['enable_thinking'])

    def test_enable_reasoning_noop_when_off(self):
        chat = FakeChat('{}')
        data = self.mixin.enable_reasoning(chat, {'model': 'x'})
        self.assertNotIn('enable_thinking', data)

    def test_extract_reasoning_passthrough_when_on(self):
        chat = FakeChat('{}', enabled_thinking=True)
        reasoning = self.mixin.extract_reasoning(chat, {'content': '答', 'reasoning_content': '思考过程'})
        self.assertEqual(reasoning, '思考过程')

    def test_extract_reasoning_empty_when_off(self):
        chat = FakeChat('{}')
        reasoning = self.mixin.extract_reasoning(chat, {'content': '答', 'reasoning_content': '思考过程'})
        self.assertEqual(reasoning, '')


class MediaEntryTest(unittest.TestCase):
    def setUp(self):
        self.mixin = ChatSwitchMixin()

    def test_asr_gate_message_when_off(self):
        chat = FakeChat()
        self.assertIn('enable_asr', self.mixin.media_entry_message(chat, 'asr'))

    def test_asr_allowed_when_on(self):
        chat = FakeChat('{}', enable_asr=True)
        self.assertEqual(self.mixin.media_entry_message(chat, 'asr'), '')

    def test_ocr_gate_message_when_off(self):
        chat = FakeChat()
        self.assertIn('enabled_ocr', self.mixin.media_entry_message(chat, 'ocr'))

    def test_ocr_allowed_when_on(self):
        chat = FakeChat('{}', enabled_ocr=True)
        self.assertEqual(self.mixin.media_entry_message(chat, 'ocr'), '')


class PromptSearchPlaceholderTest(unittest.TestCase):
    """{{search}} 占位在提示词模板中的接线。"""

    @classmethod
    def setUpClass(cls):
        from myapp import app, g
        cls.app = app
        cls.g = g

    def test_search_context_replaces_placeholder(self):
        from myapp.views.view_chat import Chat_View_Base
        base = Chat_View_Base()
        chat = FakeChat()
        chat.prompt = '参考搜索结果：{{search}}\n问题：{{query}}'
        with self.app.app_context():
            self.g.chat_search_context = '搜索到的资料'
            try:
                messages = base.generate_prompt(chat, '北京天气', False, [])
            finally:
                self.g.chat_search_context = ''
        self.assertIn('搜索到的资料', messages[0]['content'])
        self.assertIn('北京天气', messages[0]['content'])

    def test_without_search_placeholder_keeps_behavior(self):
        from myapp.views.view_chat import Chat_View_Base
        base = Chat_View_Base()
        chat = FakeChat()
        chat.prompt = '问题：{{query}}'
        with self.app.app_context():
            self.g.chat_search_context = '不应被注入'
            try:
                messages = base.generate_prompt(chat, '你好', False, [])
            finally:
                self.g.chat_search_context = ''
        self.assertEqual(messages, [{'role': 'user', 'content': '问题：你好'}])


if __name__ == '__main__':
    unittest.main()