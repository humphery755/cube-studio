# -*- coding: utf-8 -*-
"""question-* 三个算子测试：问题生成/问答对生成/问答对扩展/未配 API 显式报错。"""
import json
import os
import tempfile
import unittest
from unittest import mock

from _loader import load_module

question_generation = load_module('question-generation')
qa_generation = load_module('question-answer-generation')
qa_extension = load_module('question-answer-extension')


class QuestionGenerationTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_qgen_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.input = os.path.join(self.tmp, 'doc.txt')
        with open(self.input, 'w', encoding='utf-8') as f:
            f.write('自然语言处理是人工智能的重要方向。\n')
        self.output = os.path.join(self.tmp, 'questions.json')

    def test_no_api_url_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                question_generation.main(['--input', self.input, '--output', self.output])

    @mock.patch.object(question_generation, 'chat_completion',
                       return_value='["自然语言处理是什么？"]')
    def test_generates_questions_json(self, _chat):
        code = question_generation.main([
            '--input', self.input, '--output', self.output,
            '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            items = json.load(f)
        self.assertEqual(items[0]['question'], '自然语言处理是什么？')
        self.assertEqual(items[0]['source'], 'doc.txt')


class QaGenerationTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_qag_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.input = os.path.join(self.tmp, 'doc.txt')
        with open(self.input, 'w', encoding='utf-8') as f:
            f.write('机器学习让计算机具备学习能力。\n')
        self.output = os.path.join(self.tmp, 'qa.json')

    def test_no_api_url_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                qa_generation.main(['--input', self.input, '--output', self.output])

    @mock.patch.object(qa_generation, 'generate_qa',
                       return_value=(['机器学习是什么？'], ['让计算机学习']))
    def test_generates_alpaca(self, _mock):
        code = qa_generation.main(['--input', self.input, '--output', self.output,
                                   '--format', 'sharegpt',
                                   '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            records = json.load(f)
        self.assertEqual(records[0]['conversations'][0]['value'], '机器学习是什么？')
        self.assertEqual(records[0]['conversations'][1]['from'], 'gpt')


class QaExtensionTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_qax_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.input = os.path.join(self.tmp, 'in.json')
        with open(self.input, 'w', encoding='utf-8') as f:
            json.dump([{'instruction': 'q', 'output': 'a'}], f)
        self.output = os.path.join(self.tmp, 'out.json')

    def test_no_api_url_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                qa_extension.main(['--input', self.input, '--output', self.output])

    @mock.patch.object(qa_extension, 'expand_qa_pairs', return_value=[('q2', 'a2')])
    def test_extends_dataset(self, _mock):
        code = qa_extension.main(['--input', self.input, '--output', self.output,
                                  '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            records = json.load(f)
        self.assertEqual([r['instruction'] for r in records], ['q', 'q2'])

    def test_keep_original_false(self):
        with mock.patch.object(qa_extension, 'expand_qa_pairs', return_value=[('q2', 'a2')]):
            code = qa_extension.main(['--input', self.input, '--output', self.output,
                                      '--keep_original', 'false',
                                      '--api-url', 'http://mock/v1', '--api-key', 'k', '--model', 'm'])
        self.assertEqual(code, 0)
        with open(self.output, encoding='utf-8') as f:
            records = json.load(f)
        self.assertEqual([r['instruction'] for r in records], ['q2'])


if __name__ == '__main__':
    unittest.main()