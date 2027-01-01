"""对话 aihub 接口模式：service_config → aihub 同步推理请求 / 结果归一化 / SSE 分块。

service_config 示例（与 view_chat 帮助文本一致）：
    {
        "url": "http://app1.aihub:80/aihub/app1/api/model/app1/version/v20270101/",
        "data": {"prompt": "$text"},
        "output": "text",          # text/markdown/image/audio/video
        "req_num": 1,              # 请求次数，文生图可设 4
        "stream": "true"
    }
输入变量占位符：$text/$image/$audio/$video 分别取用户输入的文本/图片/音频/视频。
"""
import json
import os
import sys
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app
from myapp.utils import chat_aihub

URL = 'http://app1.aihub:80/aihub/app1/api/model/app1/version/v20270101/'


class _FakeChat:
    def __init__(self, service_config):
        self.service_config = json.dumps(service_config)


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text=''):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError('not json')
        return self._payload


class ParseConfigTest(unittest.TestCase):

    def test_defaults(self):
        cfg = chat_aihub.parse_config(json.dumps({'url': URL, 'data': {'prompt': '$text'}}))
        self.assertEqual(cfg['url'], URL)
        self.assertEqual(cfg['output'], 'text')
        self.assertEqual(cfg['req_num'], 1)
        self.assertFalse(cfg['stream'])

    def test_stream_string_true(self):
        cfg = chat_aihub.parse_config(json.dumps({'url': URL, 'data': {}, 'stream': 'true'}))
        self.assertTrue(cfg['stream'])

    def test_requires_url(self):
        with self.assertRaises(ValueError):
            chat_aihub.parse_config(json.dumps({'data': {}}))

    def test_rejects_unknown_output(self):
        with self.assertRaises(ValueError):
            chat_aihub.parse_config(json.dumps({'url': URL, 'data': {}, 'output': 'pdf'}))

    def test_rejects_bad_json(self):
        with self.assertRaises(ValueError):
            chat_aihub.parse_config('{not json')

    def test_req_num_and_data_types(self):
        with self.assertRaises(ValueError):
            chat_aihub.parse_config(json.dumps({'url': URL, 'data': {}, 'req_num': 0}))
        with self.assertRaises(ValueError):
            chat_aihub.parse_config(json.dumps({'url': URL, 'data': 'x'}))


class BuildPayloadTest(unittest.TestCase):

    def test_maps_variables_and_constants(self):
        payload = chat_aihub.build_payload({'prompt': '$text', 'image': '$image', 'top_p': 0.5},
                                           text='你好', image='http://x/a.jpg')
        self.assertEqual(payload, {'prompt': '你好', 'image': 'http://x/a.jpg', 'top_p': 0.5})

    def test_skips_empty_optional_inputs(self):
        payload = chat_aihub.build_payload({'prompt': '$text', 'image': '$image'}, text='hi', image=None)
        self.assertEqual(payload, {'prompt': 'hi'})

    def test_no_input_raises(self):
        with self.assertRaises(ValueError):
            chat_aihub.build_payload({'image': '$image'}, text='hi', image=None)


class NormalizeResultTest(unittest.TestCase):

    def test_text_join(self):
        out = chat_aihub.normalize_result([{'text': 'a'}, {'text': 'b'}], 'text', URL)
        self.assertEqual(out, [{'text': 'a\nb'}])

    def test_image_absolute_url(self):
        out = chat_aihub.normalize_result([{'image': '/aihub/app1/api/result/r/1.jpg'}], 'image', URL)
        self.assertEqual(out, [{'image': 'http://app1.aihub:80/aihub/app1/api/result/r/1.jpg'}])

    def test_image_keeps_http(self):
        out = chat_aihub.normalize_result([{'image': 'https://cdn/x.jpg'}], 'image', URL)
        self.assertEqual(out, [{'image': 'https://cdn/x.jpg'}])

    def test_empty_result_raises(self):
        with self.assertRaises(ValueError):
            chat_aihub.normalize_result([{'text': 'x'}], 'image', URL)


class AihubChatTest(unittest.TestCase):

    def test_non_stream_success_merges_req_num(self):
        chat = _FakeChat({'url': URL, 'data': {'prompt': '$text'}, 'output': 'text', 'req_num': 2, 'stream': 'false'})
        responses = [_FakeResp(payload={'status': 0, 'result': [{'text': 'r1'}]}),
                     _FakeResp(payload={'status': 0, 'result': [{'text': 'r2'}]})]
        with mock.patch.object(chat_aihub.requests, 'post', side_effect=responses) as post:
            status, result = chat_aihub.aihub_chat(chat, 'hello')
        self.assertEqual(status, 0)
        self.assertEqual(result['status'], 0)
        self.assertTrue(result['finish'])
        self.assertEqual(result['result'], [{'text': 'r1'}, {'text': 'r2'}])
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args[1]['json'], {'prompt': 'hello'})

    def test_stream_returns_sse_response(self):
        chat = _FakeChat({'url': URL, 'data': {'prompt': '$text'}, 'output': 'text', 'stream': 'true'})
        with app.test_request_context('/'):
            with mock.patch.object(chat_aihub.requests, 'post',
                                   return_value=_FakeResp(payload={'status': 0, 'result': [{'text': 'ok'}]})):
                status, response = chat_aihub.aihub_chat(chat, 'hi')
            self.assertEqual(status, 0)
            body = response.get_data(as_text=True)
        lines = [line for line in body.split('\n\n') if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('TQJXQKT0POF6P4D:'))
        chunk = json.loads(lines[0][len('TQJXQKT0POF6P4D:'):])
        self.assertTrue(chunk['finish'])
        self.assertEqual(chunk['result'], [{'text': 'ok'}])

    def test_http_error_returns_failure(self):
        chat = _FakeChat({'url': URL, 'data': {'prompt': '$text'}})
        with mock.patch.object(chat_aihub.requests, 'post', return_value=_FakeResp(status_code=500, payload={})):
            status, message = chat_aihub.aihub_chat(chat, 'hi')
        self.assertEqual(status, 1)
        self.assertIn('500', message)

    def test_model_status_error_returns_failure(self):
        chat = _FakeChat({'url': URL, 'data': {'prompt': '$text'}})
        with mock.patch.object(chat_aihub.requests, 'post',
                               return_value=_FakeResp(payload={'status': 1, 'message': '模型未加载'})):
            status, message = chat_aihub.aihub_chat(chat, 'hi')
        self.assertEqual(status, 1)
        self.assertIn('模型未加载', message)

    def test_non_json_response_returns_failure(self):
        chat = _FakeChat({'url': URL, 'data': {'prompt': '$text'}})
        with mock.patch.object(chat_aihub.requests, 'post', return_value=_FakeResp(payload=None, text='<html/>')):
            status, message = chat_aihub.aihub_chat(chat, 'hi')
        self.assertEqual(status, 1)
        self.assertIn('JSON', message)

    def test_connection_error_returns_failure_fast(self):
        chat = _FakeChat({'url': URL, 'data': {'prompt': '$text'}})
        with mock.patch.object(chat_aihub.requests, 'post',
                               side_effect=chat_aihub.requests.exceptions.ConnectionError('refused')):
            status, message = chat_aihub.aihub_chat(chat, 'hi')
        self.assertEqual(status, 1)
        self.assertIn('访问失败', message)

    def test_invalid_config_returns_failure(self):
        chat = _FakeChat({'data': {}})
        status, message = chat_aihub.aihub_chat(chat, 'hi')
        self.assertEqual(status, 1)
        self.assertIn('配置', message)


if __name__ == '__main__':
    unittest.main()
