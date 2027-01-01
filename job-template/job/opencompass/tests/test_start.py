# -*- coding: utf-8 -*-
"""opencompass 算子测试（命令行构造，不依赖 opencompass 安装）。

运行：cd job-template && PYTHONPATH=job/opencompass ../.venv/bin/python -m unittest discover -s job/opencompass/tests
"""
import ast
import os
import sys
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import start  # noqa: E402

EXPECTED_FLAGS = {'--model_path', '--datasets', '--hf_type', '--output_path'}


class OpenCompassTest(unittest.TestCase):
    def test_flags(self):
        tree = ast.parse(open(os.path.join(OP_DIR, 'start.py'), encoding='utf-8').read())
        flags = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == 'add_argument' and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    flags.add(arg.value)
        self.assertEqual(flags, EXPECTED_FLAGS)

    def test_defaults(self):
        args = start.build_parser().parse_args([])
        self.assertEqual(args.hf_type, 'chat')
        self.assertEqual(args.datasets, 'gsm8k')

    def test_single_model_command(self):
        args = start.build_parser().parse_args([
            '--model_path', '/mnt/model_a', '--datasets', 'gsm8k,cmmlu',
            '--hf_type', 'base', '--output_path', '/tmp/out',
        ])
        cmds = start.build_commands(args)
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertEqual(cmd[0], 'opencompass')
        self.assertIn('--hf-path', cmd)
        self.assertEqual(cmd[cmd.index('--hf-path') + 1], '/mnt/model_a')
        self.assertEqual(cmd[cmd.index('--hf-type') + 1], 'base')
        self.assertEqual(cmd[cmd.index('-w') + 1], '/tmp/out')
        # datasets 展开为独立位置参数
        idx = cmd.index('--datasets')
        self.assertEqual(cmd[idx + 1:idx + 3], ['gsm8k', 'cmmlu'])

    def test_multi_model_uses_slug_subdir(self):
        args = start.build_parser().parse_args([
            '--model_path', '/mnt/model_a,/mnt/model_b',
            '--output_path', '/tmp/out',
        ])
        cmds = start.build_commands(args)
        self.assertEqual(len(cmds), 2)
        self.assertEqual(cmds[0][cmds[0].index('-w') + 1], '/tmp/out/model_a')
        self.assertEqual(cmds[1][cmds[1].index('-w') + 1], '/tmp/out/model_b')

    def test_empty_model_raises(self):
        args = start.build_parser().parse_args(['--model_path', ''])
        with self.assertRaises(ValueError):
            start.build_commands(args)

    def test_chinese_comma_supported(self):
        self.assertEqual(start.split_csv('a，b , c'), ['a', 'b', 'c'])


if __name__ == '__main__':
    unittest.main()
