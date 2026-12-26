# -*- coding: utf-8 -*-
"""nlp-replace-private-data 测试：替换约定/自定义词/空文件跳过/非法参数。"""
import os
import tempfile
import unittest

from _loader import load_module

replace_data = load_module('replace-data')


class ReplaceDataTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self.tmp = tempfile.mkdtemp(prefix='nlp_replace_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _write(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_replace_email_ip_number(self):
        inp = self._write('in.txt', '写信给 bob@example.com 或访问 192.168.1.1，号码 13800138000\n')
        out = os.path.join(self.tmp, 'out.txt')
        code = replace_data.main([
            '--input_file_path', inp,
            '--save_file_path', out,
            '--replace_email', 'true',
            '--replace_ip', 'true',
            '--replace_number', 'true',
        ])
        self.assertEqual(code, 0)
        with open(out, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('PI:EMAIL', text)
        self.assertIn('PI:IP', text)
        self.assertIn('PI:NUMBER', text)
        self.assertNotIn('bob@example.com', text)
        self.assertNotIn('192.168.1.1', text)

    def test_custom_spec_word_regex(self):
        inp = self._write('in.txt', '公司A比公司A更优\n')
        out = os.path.join(self.tmp, 'out.txt')
        replace_data.main(['--input_file_path', inp, '--save_file_path', out,
                           '--replace_spec_word', '公司A:某公司'])
        with open(out, encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn('公司A', text)
        self.assertIn('某公司', text)

    def test_empty_file_skipped(self):
        inp = self._write('empty.txt', '   ')
        out_dir = os.path.join(self.tmp, 'out')
        code = replace_data.main(['--input_file_path', inp, '--save_file_path', out_dir,
                                  '--replace_email', 'true'])
        self.assertEqual(code, 0)
        # 空文件跳过不保留 → 目录下无输出
        self.assertFalse(os.path.exists(os.path.join(out_dir, 'empty.txt')))

    def test_invalid_spec_word_entry(self):
        inp = self._write('in.txt', 'x\n')
        with self.assertRaises(ValueError):
            replace_data.main(['--input_file_path', inp,
                               '--save_file_path', os.path.join(self.tmp, 'o.txt'),
                               '--replace_spec_word', '没有冒号的普通字符串'])


if __name__ == '__main__':
    unittest.main()