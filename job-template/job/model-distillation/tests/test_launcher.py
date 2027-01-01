# -*- coding: utf-8 -*-
"""model-distillation 算子测试（参数映射/数据集解析，不依赖 torch/trl）。

运行：cd job-template && PYTHONPATH=job/model-distillation ../.venv/bin/python -m unittest discover -s job/model-distillation/tests
"""
import ast
import json
import os
import sys
import tempfile
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import launcher  # noqa: E402

EXPECTED_FLAGS = {
    '--teacher_model', '--student_model', '--output_dir', '--method', '--dataset',
    '--max_length', '--epochs', '--learning_rate', '--batch_size',
    '--gradient_accumulation_steps', '--temperature', '--alpha', '--lora_rank',
    '--lora_alpha', '--merge_lora',
}


class DummyTok:
    pass


class DummyNewTrainer:
    def __init__(self, model=None, processing_class=None):
        pass


class DummyOldTrainer:
    def __init__(self, model=None, tokenizer=None):
        pass


class ModelDistillationTest(unittest.TestCase):
    def test_flags(self):
        tree = ast.parse(open(os.path.join(OP_DIR, 'launcher.py'), encoding='utf-8').read())
        flags = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == 'add_argument' and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    flags.add(arg.value)
        self.assertEqual(flags, EXPECTED_FLAGS)

    def test_defaults(self):
        args = launcher.build_parser().parse_args([])
        self.assertEqual(args.method, 'kd')
        self.assertEqual(args.temperature, 2.0)
        self.assertEqual(args.alpha, 0.5)
        self.assertEqual(args.lora_rank, 8)

    def test_configs(self):
        args = launcher.build_parser().parse_args([
            '--lora_rank', '16', '--lora_alpha', '32', '--output_dir', '/tmp/out',
            '--max_length', '2048',
        ])
        lora = launcher.build_lora_config(args)
        self.assertEqual(lora['r'], 16)
        self.assertEqual(lora['lora_alpha'], 32)
        gkd = launcher.build_gkd_config(args)
        self.assertEqual(gkd['lmbda'], 0.5)
        self.assertEqual(gkd['max_length'], 2048)
        sft = launcher.build_sft_config(args)
        self.assertEqual(sft['output_dir'], '/tmp/out')

    def test_load_dataset_jsonl_and_txt(self):
        tmp = tempfile.mkdtemp(prefix='md_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        jsonl = os.path.join(tmp, 'd.jsonl')
        with open(jsonl, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps({'prompt': 'q', 'response': 'a'}) + '\n')
            handle.write(json.dumps({'text': 'plain text'}) + '\n')
        rows = launcher.load_distill_dataset(jsonl)
        self.assertEqual(rows[0]['prompt'], 'q')
        self.assertEqual(rows[1]['text'], 'plain text')
        txt = os.path.join(tmp, 'd.txt')
        with open(txt, 'w', encoding='utf-8') as handle:
            handle.write('line one\nline two\n')
        self.assertEqual(len(launcher.load_distill_dataset(txt)), 2)
        with self.assertRaises(FileNotFoundError):
            launcher.load_distill_dataset(os.path.join(tmp, 'missing.jsonl'))

    def test_render_dataset_fallback(self):
        rows = [{'prompt': 'q', 'response': 'a'}, {'text': 'raw'}]
        rendered = launcher.render_dataset(rows, DummyTok())
        self.assertEqual(rendered[0]['text'], 'q\na')
        self.assertEqual(rendered[1]['text'], 'raw')

    def test_trainer_tokenizer_kwargs_compat(self):
        tok = object()
        self.assertEqual(launcher.trainer_tokenizer_kwargs(DummyNewTrainer, tok),
                         {'processing_class': tok})
        self.assertEqual(launcher.trainer_tokenizer_kwargs(DummyOldTrainer, tok),
                         {'tokenizer': tok})


if __name__ == '__main__':
    unittest.main()
