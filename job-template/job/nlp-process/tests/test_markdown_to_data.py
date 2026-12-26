# -*- coding: utf-8 -*-
"""markdown-to-qa 测试：分块生成/质量门禁重试/未配 API 显式报错。"""
import json
import os
import tempfile
import unittest
from unittest import mock

from _loader import load_module

markdown = load_module('markdown-to-data')


def _ctx_reply():
    return json.dumps({'summary': '简介', 'key_points': ['a'], 'entities': ['x']}, ensure_ascii=False)


def _qa_reply():
    return json.dumps([{'question': '什么是机器学习？', 'answer': '让计算机从数据学习'}])


class MarkdownToDataTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_md_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.input = os.path.join(self.tmp, 'doc.md')
        with open(self.input, 'w', encoding='utf-8') as f:
            f.write('# 标题\n\n机器学习让计算机从数据中自动学习规律。\n')
        self.output = os.path.join(self.tmp, 'out.json')

    def test_no_api_url_raises(self):
        import os as _os
        with mock.patch.dict(_os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                markdown.main(['--input', self.input, '--output', self.output])

    @mock.patch.object(markdown, 'quality_score', return_value=0.9)
    @mock.patch.object(markdown, 'generate_qa', return_value=(
        ['什么是机器学习？'], ['让计算机从数据学习']))
    @mock.patch.object(markdown, 'extract_context', return_value={
        'summary': 's', 'key_points': ['k'], 'entities': []})
    def test_produces_alpaca_dataset(self, _ctx, _qa, _score):
        code = markdown.main(['--input', self.input, '--output', self.output,
                              '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm',
                              '--min_quality_score', '0.7', '--min_chunk_chars', '1'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            records = json.load(f)
        self.assertEqual(records[0]['instruction'], '什么是机器学习？')
        self.assertEqual(records[0]['output'], '让计算机从数据学习')
        self.assertTrue(os.path.exists(self.output + '.metadata.json'))

    @mock.patch.object(markdown, 'quality_score', side_effect=[0.4, 0.5, 0.95])
    @mock.patch.object(markdown, 'generate_qa', side_effect=[
        (['q1'], ['a1']), (['q2'], ['a2']), (['q3'], ['a3'])])
    @mock.patch.object(markdown, 'extract_context', return_value={
        'summary': 's', 'key_points': [], 'entities': []})
    def test_low_score_retries_then_keeps(self, _ctx, _qa, _score):
        code = markdown.main(['--input', self.input, '--output', self.output,
                              '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm',
                              '--min_quality_score', '0.7', '--max_quality_retry', '2', '--min_chunk_chars', '1'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            output_q = [r['instruction'] for r in json.load(f)]
        # 低分两条被重试，最终保留达到质量分的 q3
        self.assertEqual(output_q, ['q3'])


if __name__ == '__main__':
    unittest.main()