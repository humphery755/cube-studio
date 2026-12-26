# -*- coding: utf-8 -*-
"""nlp-analyze-data 测试：分类批处理/分布汇总输出/未配 API 显式报错。"""
import json
import os
import tempfile
import unittest
from unittest import mock

from _loader import load_module

analyze_data = load_module('analyze-data')


def _reply(entries):
    return json.dumps(entries, ensure_ascii=False)


class AnalyzeDataTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_analyze_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.input = os.path.join(self.tmp, 'in.txt')
        with open(self.input, 'w', encoding='utf-8') as f:
            f.write('机器学习让计算机从数据中学习\n自然语言处理研究人类语言\n深度学习推动人工智能发展\n')
        self.output = os.path.join(self.tmp, 'out')

    def test_no_api_url_exits_nonzero(self):
        """未配 API_URL：显式 ValueError（run_cli 映射为非零退出）。"""
        from common import run_cli
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                analyze_data.main(['--input', self.input, '--output', self.output])

    @mock.patch.object(analyze_data, 'chat_completion')
    def test_classifies_and_writes_csv(self, mock_chat):
        mock_chat.return_value = _reply([
            {'domain': '科技', 'task': '分类', 'language': 'zh'},
            {'domain': '科技', 'task': '分类', 'language': 'zh'},
            {'domain': '科技', 'task': '分类', 'language': 'zh'},
        ])
        code = analyze_data.main(['--input', self.input, '--output', self.output,
                                  '--api-url', 'http://mock/v1', '--api-key', 'k',
                                  '--model', 'm', '--plots', 'false'])
        self.assertEqual(code, 0)
        with open(os.path.join(self.output, 'quality_metrics.csv'), encoding='utf-8') as f:
            rows = f.read().strip().splitlines()
        self.assertEqual(len(rows), 4)  # header + 3 条
        self.assertIn('domain', rows[0])
        with open(os.path.join(self.output, 'summary.csv'), encoding='utf-8') as f:
            summary = f.read()
        self.assertIn('科技', summary)

    @mock.patch.object(analyze_data, 'chat_completion')
    def test_constraint_prompt_contains_categories(self, mock_chat):
        mock_chat.return_value = _reply([
            {'domain': 'd1', 'task': 't1', 'language': 'zh'}])
        analyze_data.classify_batch({'api_url': '', 'api_key': '', 'model': '', 'params': {}},
                                    ['文本'], ['d1', 'd2'], [], [])
        prompt = mock_chat.call_args[0][1][1]['content']
        self.assertIn('d1', prompt)
        self.assertIn('d2', prompt)

    @mock.patch.object(analyze_data, 'chat_completion')
    def test_model_shortfall_filled_unknown(self, mock_chat):
        mock_chat.return_value = _reply([{'domain': 'a', 'task': 't', 'language': 'zh'}])
        result = analyze_data.classify_batch({'api_url': '', 'api_key': '', 'model': '', 'params': {}},
                                             ['一', '二'], [], [], [])
        self.assertEqual(result[0]['domain'], 'a')
        self.assertEqual(result[1]['domain'], 'unknown')


if __name__ == '__main__':
    unittest.main()