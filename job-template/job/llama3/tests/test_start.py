# -*- coding: utf-8 -*-
"""llama3 算子测试（torchtune 适配层，不依赖 torch/torchtune）。

运行：cd job-template && PYTHONPATH=job/llama3 ../.venv/bin/python -m unittest discover -s job/llama3/tests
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
    '--recipe', '--config_name', '--checkpoint_dir', '--tokenizer_path', '--output_dir',
    '--dataset_source', '--dataset_split', '--dataset_conversation_column', '--epochs',
    '--batch_size', '--gradient_accumulation_steps', '--learning_rate', '--max_steps',
    '--lora_rank', '--lora_alpha', '--save_every_n_epochs', '--seed', '--device',
}


class Llama3Test(unittest.TestCase):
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

    def test_default_config_defaults(self):
        args = start.build_parser().parse_args([])
        self.assertEqual(args.recipe, 'lora_finetune_single_device')
        self.assertEqual(args.device, 'cuda')

    def test_overrides_include_model_paths_and_lora(self):
        args = start.build_parser().parse_args([
            '--checkpoint_dir', '/models/llama3', '--tokenizer_path', '/models/llama3/tokenizer.model',
            '--output_dir', '/tmp/out', '--dataset_source', '/data/train.json',
            '--lora_rank', '16', '--lora_alpha', '32', '--max_steps', '100',
        ])
        overrides = start.build_tune_overrides(args)
        self.assertIn('output_dir=/tmp/out', overrides)
        self.assertIn('checkpointer.checkpoint_dir=/models/llama3', overrides)
        self.assertIn('tokenizer.path=/models/llama3/tokenizer.model', overrides)
        self.assertIn('dataset.source=/data/train.json', overrides)
        self.assertIn('model.lora_rank=16', overrides)
        self.assertIn('model.lora_alpha=32', overrides)
        self.assertIn('max_steps=100', overrides)

    def test_full_finetune_omits_lora_overrides(self):
        args = start.build_parser().parse_args([
            '--recipe', 'full_finetune_single_device', '--checkpoint_dir', '/m',
            '--tokenizer_path', '/m/tok',
        ])
        overrides = start.build_tune_overrides(args)
        self.assertFalse(any(o.startswith('model.lora') for o in overrides))

    def test_command_requires_checkpoint(self):
        args = start.build_parser().parse_args([])
        with self.assertRaises(ValueError):
            start.build_command(args)

    def test_command_build(self):
        args = start.build_parser().parse_args([
            '--checkpoint_dir', '/m', '--tokenizer_path', '/m/tok',
        ])
        cmd = start.build_command(args)
        self.assertIn('run', cmd)
        self.assertIn('lora_finetune_single_device', cmd)
        self.assertIn('llama3/8B_lora_single_device', cmd)


if __name__ == '__main__':
    unittest.main()
