# -*- coding: utf-8 -*-
"""common 共享工具测试：LLM 配置解析/请求构造/JSON 抽取/文件展开/CLI 退出码。"""
import os
import tempfile
import unittest
from unittest import mock

from _loader import load_module

common = load_module('common')


class ResolveLlmConfigTest(unittest.TestCase):
    def test_missing_url_explicit_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                common.resolve_llm_config('', '', 'gpt-4', '')

    def test_cli_overrides_env(self):
        with mock.patch.dict(os.environ, {'API_URL': 'http://env/v1', 'API_KEY': 'ek',
                                          'MODEL': 'em'}, clear=True):
            cfg = common.resolve_llm_config('http://cli/v2', 'ck', 'cm', '')
        self.assertEqual(cfg['api_url'], 'http://cli/v2/chat/completions')
        self.assertEqual(cfg['model'], 'cm')

    def test_appends_v1_suffix(self):
        cfg = common.resolve_llm_config('http://host:8000', 'k', 'm', '')
        self.assertEqual(cfg['api_url'], 'http://host:8000/v1/chat/completions')

    def test_invalid_llm_params_rejected(self):
        with self.assertRaises(ValueError):
            common.resolve_llm_config('http://h/v1', 'k', 'm', 'not-json')


class ChatCompletionTest(unittest.TestCase):
    @mock.patch('requests.post')
    def test_builds_openai_compatible_request(self, mock_post):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {'choices': [{'message': {'content': 'ok'}}]}
        cfg = {'api_url': 'http://h/v1/chat/completions', 'api_key': 'k',
               'model': 'm', 'params': {'temperature': 0.5, 'max_tokens': 100}}
        result = common.chat_completion(cfg, [{'role': 'user', 'content': 'hi'}])
        self.assertEqual(result, 'ok')
        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], 'http://h/v1/chat/completions')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer k')
        payload = kwargs['json']
        self.assertEqual(payload['model'], 'm')
        self.assertEqual(payload['messages'][0]['content'], 'hi')

    @mock.patch('requests.post')
    def test_http_error_raises(self, mock_post):
        mock_post.return_value.status_code = 500
        mock_post.return_value.text = 'boom'
        cfg = {'api_url': 'http://h/v1/chat/completions', 'api_key': '', 'model': 'm', 'params': {}}
        with self.assertRaises(RuntimeError):
            common.chat_completion(cfg, [{'role': 'user', 'content': 'hi'}])


class ExtractJsonTest(unittest.TestCase):
    def test_plain_object(self):
        self.assertEqual(common.extract_json('{"a":1}'), {'a': 1})

    def test_fenced_code_block(self):
        self.assertEqual(common.extract_json('```json\n{"a": 1}\n```'), {'a': 1})

    def test_missing_object_raises(self):
        with self.assertRaises(ValueError):
            common.extract_json('no json here')


class IterInputFilesTest(unittest.TestCase):
    def test_dir_recursive(self):
        import shutil
        tmp = tempfile.mkdtemp(prefix='nlp_io_')
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        os.makedirs(os.path.join(tmp, 'sub'))
        open(os.path.join(tmp, 'a.md'), 'w').close()
        open(os.path.join(tmp, 'sub', 'b.md'), 'w').close()
        self.assertEqual(len(common.iter_input_files(tmp)), 2)

    def test_missing_path_raises(self):
        with self.assertRaises(ValueError):
            common.iter_input_files('/no/such/path')


class RunCliTest(unittest.TestCase):
    def test_error_maps_to_exit(self):
        from common import run_cli

        def bad_main():
            raise ValueError('kaput')
        with self.assertRaises(SystemExit) as ctx:
            run_cli(bad_main)
        self.assertEqual(ctx.exception.code, 1)

    def test_success_exits_zero(self):
        from common import run_cli
        with self.assertRaises(SystemExit) as ctx:
            run_cli(lambda: 0)
        self.assertEqual(ctx.exception.code, 0)


if __name__ == '__main__':
    unittest.main()