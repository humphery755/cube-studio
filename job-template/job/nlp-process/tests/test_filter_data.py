# -*- coding: utf-8 -*-
"""nlp-filter-data 测试：质量矩阵判定/敏感词/非法范围参数。"""
import os
import tempfile
import unittest

from _loader import load_module

filter_data = load_module('filter-data')


def _clean_chinese_text():
    """低重复、高中文占比的合规文本（多主题自然句，非复读）。"""
    return ('自然语言处理研究计算机如何理解与生成人类语言，机器翻译和信息检索是典型应用。'
            '近年来预训练模型显著提升了文本分类与问答任务的效果，推动了智能客服等产业落地。'
            '数据质量过滤会检查字数、重复率、特殊字符比例和敏感词等指标，'
            '从而为模型训练筛选可靠的语料，这一环节在训练流水线中十分关键。')


class FilterDataTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_filter_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _write(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_clean_doc_kept(self):
        inp = self._write('in.txt', _clean_chinese_text())
        out = os.path.join(self.tmp, 'out.txt')
        code = filter_data.main(['--input_file_path', inp, '--save_file_path', out])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(out))

    def test_sensitive_word_flagged(self):
        inp = self._write('in.txt', '这是一段正常文档内容，不涉及其它' + '赌博' * 3)
        out = os.path.join(self.tmp, 'out.txt')
        code = filter_data.main(['--input_file_path', inp, '--save_file_path', out,
                                 '--sensitive_word_rate', '0.005'])
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(out))  # 命中敏感词被丢弃

    def test_char_num_range_rejects_out_of_bounds(self):
        short = self._write('short.txt', '短')
        out = os.path.join(self.tmp, 'out.txt')
        code = filter_data.main(['--input_file_path', short, '--save_file_path', out,
                                 '--char_num', '100-1000'])
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(out))

    def test_invalid_range_explicit_error(self):
        inp = self._write('in.txt', 'x')
        with self.assertRaises(ValueError):
            filter_data.main(['--input_file_path', inp,
                              '--save_file_path', os.path.join(self.tmp, 'o.txt'),
                              '--char_num', 'not-a-range'])

    def test_perplexity_dead_param_removed(self):
        """官方注记的死参 --perplexity 已剔除：传入即被 argparse 拒绝。"""
        inp = self._write('in.txt', 'x')
        with self.assertRaises(SystemExit):
            filter_data.main(['--input_file_path', inp, '--save_file_path',
                              os.path.join(self.tmp, 'o.txt'),
                              '--perplexity', '1110'])


if __name__ == '__main__':
    unittest.main()