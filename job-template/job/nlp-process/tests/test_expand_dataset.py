# -*- coding: utf-8 -*-
"""expand-qa（expand-dataset.py）测试：rule 增强/llm 扩展/未配 API 显式报错。"""
import json
import os
import random
import tempfile
import unittest
from unittest import mock

from _loader import load_module

expand = load_module('expand-dataset')


class ExpandDatasetTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_expand_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.input = os.path.join(self.tmp, 'in.json')
        with open(self.input, 'w', encoding='utf-8') as f:
            json.dump([{'instruction': '机器学习是什么？', 'output': '让计算机学习'}], f)
        self.output = os.path.join(self.tmp, 'out.json')

    def test_llm_mode_without_api_url_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                expand.main(['--input', self.input, '--output', self.output,
                             '--augment_mode', 'llm'])

    @mock.patch.object(expand, 'expand_qa_pairs', return_value=[('新q', '新a')])
    def test_llm_mode_outputs_keep_original(self, _mock_expand):
        code = expand.main(['--input', self.input, '--output', self.output,
                            '--augment_mode', 'llm',
                            '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            records = json.load(f)
        instructions = [r['instruction'] for r in records]
        self.assertEqual(len(records), 2)
        self.assertIn('机器学习是什么？', instructions)
        self.assertIn('新q', instructions)

    def test_rule_mode_synonym_replace(self):
        code = expand.main([
            '--input', self.input, '--output', self.output,
            '--augment_mode', 'rule',
            '--augment_methods', 'synonym_replace',
            '--synonym_dict', '{"机器学习": ["ML"]}',
            '--replace_prob', '1.0',
            '--augment_fields', 'instruction',
            '--random_seed', '1',
        ])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            records = json.load(f)
        # 原始 + 增强（增强后 instruction 含替换词）
        self.assertEqual(len(records), 2)
        augmented = [r for r in records if 'ML' in r['instruction']]
        self.assertTrue(augmented)

    def test_rule_every_method_applies(self):
        text = '机器学习是人工智能的一个分支'
        probs = {'replace': 1.0, 'insert': 1.0, 'swap': 1.0, 'delete': 1.0}
        changed, used = expand.rule_augment_text(
            text, list(expand.METHODS), {'机器学习': ['ML']}, {'分支': ['支']},
            ['前缀词'], probs, random.Random(1))
        self.assertNotEqual(changed, text)
        self.assertTrue(used)

    def test_invalid_method_explicit_error(self):
        with self.assertRaises(ValueError):
            expand.parse_methods('not_a_method')


if __name__ == '__main__':
    unittest.main()