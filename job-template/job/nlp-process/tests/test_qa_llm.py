# -*- coding: utf-8 -*-
"""qa_llm 共享逻辑测试：分块/规则摘要/组装/解析/扩展/数据集读取。"""
import json
import os
import tempfile
import unittest
from unittest import mock

from _loader import load_module

qa_llm = load_module('qa_llm')


class ChunkTextTest(unittest.TestCase):
    def test_overlapping_chunks(self):
        chunks = qa_llm.chunk_text('0123456789', 5, 1)
        self.assertEqual(chunks, ['01234', '45678', '89'])

    def test_invalid_overlap(self):
        with self.assertRaises(ValueError):
            qa_llm.chunk_text('abc', 5, 6)

    def test_empty_gives_no_chunks(self):
        self.assertEqual(qa_llm.chunk_text('', 10, 0), [])


class RuleSummaryTest(unittest.TestCase):
    def test_fallback_summary(self):
        out = qa_llm.rule_summary('第一句是标题。\n第二句内容。')
        self.assertEqual(out['summary'], '第一句是标题。')
        self.assertIsInstance(out['key_points'], list)


class AssembleTest(unittest.TestCase):
    def test_alpaca_shape(self):
        out = qa_llm.assemble([('q', 'a')], 'alpaca')
        self.assertEqual(out, [{'instruction': 'q', 'input': '', 'output': 'a'}])

    def test_sharegpt_shape(self):
        out = qa_llm.assemble([('q', 'a')], 'sharegpt')
        self.assertEqual(out[0]['conversations'][0], {'from': 'human', 'value': 'q'})
        self.assertEqual(out[0]['conversations'][1], {'from': 'gpt', 'value': 'a'})

    def test_invalid_format(self):
        with self.assertRaises(ValueError):
            qa_llm.assemble([('q', 'a')], 'bogus')


class ParseQaListTest(unittest.TestCase):
    def test_parse_keys(self):
        self.assertEqual(qa_llm.parse_qa_list('[{"question":"q","answer":"a"}]'), [('q', 'a')])

    def test_fenced_and_filtered(self):
        out = qa_llm.parse_qa_list('```json\n[{"question":"q","answer":"a"},'
                                   '{"question":"x","answer":""}]\n```')
        self.assertEqual(out, [('q', 'a')])


class ExpandQaPairsTest(unittest.TestCase):
    def test_returns_new_variants(self):
        reply = '[{"question":"q1","answer":"a1"},{"question":"q2","answer":"a2"}]'
        with mock.patch.object(qa_llm, 'chat_completion', return_value=reply):
            added = qa_llm.expand_qa_pairs({'api_url': '', 'api_key': '', 'model': '', 'params': {}},
                                           [('原q', '原a')], 2)
        self.assertEqual(len(added), 2)
        self.assertNotEqual(added[0], ('原q', '原a'))


class LoadRecordsTest(unittest.TestCase):
    def _write(self, data):
        path = os.path.join(tempfile.mkdtemp(prefix='nlp_qa_'), 'in.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(data)
        return path

    def test_detect_sharegpt(self):
        path = self._write(json.dumps([{'conversations': [{'from': 'human', 'value': 'q'},
                                                          {'from': 'gpt', 'value': 'a'}]}]))
        self.assertEqual(qa_llm.load_records(path), [('q', 'a')])

    def test_detect_alpaca(self):
        path = self._write(json.dumps([{'instruction': 'q', 'output': 'a'}]))
        self.assertEqual(qa_llm.load_records(path), [('q', 'a')])

    def test_invalid_format_raises(self):
        path = self._write(json.dumps([{'other': 1}]))
        with self.assertRaises(ValueError):
            qa_llm.load_records(path)


if __name__ == '__main__':
    unittest.main()