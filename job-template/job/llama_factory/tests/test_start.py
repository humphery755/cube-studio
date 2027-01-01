#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""llama-factory 算子目录契约测试（旧模板 qwen2/chatglm4/llama-factory 兼容目录）。

运行：cd job-template && PYTHONPATH=job/llama_factory ../.venv/bin/python -m unittest discover -s job/llama_factory/tests
"""
import ast
import importlib.util
import os
import sys
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import cube_common  # noqa: E402

SFT_FLAGS = {
    '--stage', '--do_train', '--model_name', '--model_path', '--dataset', '--template',
    '--finetuning_type', '--lora_target', '--output_dir', '--per_device_train_batch_size',
    '--gradient_accumulation_steps', '--lr_scheduler_type', '--logging_steps', '--save_steps',
    '--learning_rate', '--num_train_epochs', '--max_samples', '--max_grad_norm',
    '--quantization_bit', '--fp16', '--merge_lora',
}


def load_start():
    path = os.path.join(OP_DIR, 'start.py')
    spec = importlib.util.spec_from_file_location('llama_factory_start', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def script_flags():
    tree = ast.parse(open(os.path.join(OP_DIR, 'start.py'), encoding='utf-8').read())
    flags = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                flags.add(arg.value)
    return flags


class LlamaFactoryCompatTest(unittest.TestCase):
    def test_flags_match_sft_contract(self):
        self.assertEqual(script_flags(), SFT_FLAGS)

    def test_parse_defaults_and_mapping(self):
        start = load_start()
        args = start.build_parser().parse_args(['--model_path', '/models/qwen2', '--template', 'qwen'])
        self.assertEqual(args.stage, 'sft')
        cfg = cube_common.build_train_config(args)
        self.assertEqual(cfg['model_name_or_path'], '/models/qwen2')
        self.assertEqual(cfg['template'], 'qwen')
        self.assertEqual(cfg['stage'], 'sft')


if __name__ == '__main__':
    unittest.main()
