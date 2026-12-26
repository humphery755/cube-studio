# -*- coding: utf-8 -*-
"""nlp-clean-data 测试：样例输入产出官方约定输出、非法参数显式报错。

运行：cd job-template && PYTHONPATH=job/nlp-process ../.venv/bin/python -m unittest discover -s job/nlp-process/tests
"""
import os
import tempfile
import unittest

from _loader import load_module

clean_data = load_module('clean-data')


class CleanDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='nlp_clean_')
        self.addCleanup(self._clean)
        self._files = []

    def _clean(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_basic_clean_outputs_official_style(self):
        inp = self._write('in.txt', '  繁體  測試  ，重複\n#tag# 清除\n')
        out = os.path.join(self.tmp, 'out.txt')
        code = clean_data.main([
            '--input_file_path', inp,
            '--save_file_path', out,
            '--remove_invisible_char', 'true',
            '--standard_spaces', 'true',
            '--traditional_to_simplified', 'true',
            '--remove_topic_tags', 'true',
            '--normalize_formats', 'true',
        ])
        self.assertEqual(code, 0)
        with open(out, encoding='utf-8') as f:
            result = f.read()
        self.assertIn('繁体 测试', result)  # 繁转简：繁體→繁体，測試→测试
        self.assertIn('重复', result)       # 重複→重复
        self.assertNotIn('#tag#', result)

    def test_duplicate_lines_removed(self):
        inp = self._write('in.txt', 'a\nb\na\nc\n')
        out = os.path.join(self.tmp, 'out.txt')
        code = clean_data.main([
            '--input_file_path', inp,
            '--save_file_path', out,
            '--remove_duplicates', 'true',
            '--dedupe_unit', 'line',
            '--dedupe_scope', 'file',
        ])
        self.assertEqual(code, 0)
        with open(out, encoding='utf-8') as f:
            lines = [l for l in f.read().splitlines() if l]
        self.assertEqual(lines, ['a', 'b', 'c'])

    def test_missing_remove_drops_records(self):
        inp = self._write('in.txt', 'good\nN/A\nempty\n')
        out = os.path.join(self.tmp, 'out.txt')
        code = clean_data.main([
            '--input_file_path', inp,
            '--save_file_path', out,
            '--missing_strategy', 'remove',
            '--missing_tokens', 'N/A',
        ])
        self.assertEqual(code, 0)
        with open(out, encoding='utf-8') as f:
            content = f.read()
        self.assertNotIn('N/A', content)
        self.assertIn('good', content)

    def test_invalid_bool_value_explicit_error(self):
        inp = self._write('in.txt', 'x\n')
        with self.assertRaises(ValueError):
            clean_data.main([
                '--input_file_path', inp,
                '--save_file_path', os.path.join(self.tmp, 'o.txt'),
                '--remove_emoticons', 'maybe',  # 非法布尔
            ])

    def test_report_json_written(self):
        inp = self._write('in.txt', 'hello\n')
        out = os.path.join(self.tmp, 'out.txt')
        report = os.path.join(self.tmp, 'report.json')
        clean_data.main(['--input_file_path', inp, '--save_file_path', out,
                         '--report_file_path', report])
        import json
        with open(report, encoding='utf-8') as f:
            data = json.load(f)
        self.assertEqual(data['input_files'], 1)
        self.assertEqual(data['output_files'], 1)


if __name__ == '__main__':
    unittest.main()