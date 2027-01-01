# -*- coding: utf-8 -*-
"""llm-prune 算子测试（LLM-Pruner CLI 映射，不依赖 torch）。

运行：cd job-template && PYTHONPATH=job/llm-prune ../.venv/bin/python -m unittest discover -s job/llm-prune/tests
"""
import ast
import os
import sys
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import start  # noqa: E402

EXPECTED_FLAGS = {
    '--base_model', '--output_path', '--pruning_ratio', '--pruner_type', '--prune_mode',
    '--layer', '--block_attention_layer_start', '--block_attention_layer_end',
    '--block_mlp_layer_start', '--block_mlp_layer_end', '--iterative_steps',
    '--global_pruning', '--grouping_strategy', '--taylor', '--num_examples',
}


class LlmPruneTest(unittest.TestCase):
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
        args = start.build_parser().parse_args(['--base_model', '/m'])
        self.assertEqual(args.pruning_ratio, 0.25)
        self.assertEqual(args.pruner_type, 'taylor')
        self.assertEqual(args.prune_mode, 'block_wise')
        self.assertEqual(args.taylor, 'param_first')
        self.assertFalse(args.global_pruning)

    def test_block_wise_command(self):
        args = start.build_parser().parse_args([
            '--base_model', '/models/llama', '--global_pruning', 'true',
            '--iterative_steps', '3',
        ])
        cmd = start.build_prune_command(args)
        self.assertTrue(cmd[1].endswith('hf_prune.py'))
        self.assertEqual(cmd[cmd.index('--base_model') + 1], '/models/llama')
        self.assertIn('--block_wise', cmd)
        self.assertIn('--global_pruning', cmd)
        self.assertIn('--save_model', cmd)
        self.assertEqual(cmd[cmd.index('--iterative_steps') + 1], '3')

    def test_channel_and_layer_modes(self):
        args = start.build_parser().parse_args(['--base_model', '/m', '--prune_mode', 'channel_wise'])
        self.assertIn('--channel_wise', start.build_prune_command(args))
        args = start.build_parser().parse_args(['--base_model', '/m', '--prune_mode', 'layer_wise',
                                                '--layer', '16'])
        cmd = start.build_prune_command(args)
        self.assertIn('--layer_wise', cmd)
        self.assertEqual(cmd[cmd.index('--layer') + 1], '16')

    def test_invalid_ratio_and_model(self):
        args = start.build_parser().parse_args(['--base_model', '/m', '--pruning_ratio', '1.2'])
        with self.assertRaises(ValueError):
            start.build_prune_command(args)
        args = start.build_parser().parse_args([])
        with self.assertRaises(ValueError):
            start.build_prune_command(args)


if __name__ == '__main__':
    unittest.main()
