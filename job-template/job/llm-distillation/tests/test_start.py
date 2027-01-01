# -*- coding: utf-8 -*-
"""llm-distillation 算子测试（参数映射/数据过滤，不依赖 torch/trl）。

运行：cd job-template && PYTHONPATH=job/llm-distillation ../.venv/bin/python -m unittest discover -s job/llm-distillation/tests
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

import start  # noqa: E402

EXPECTED_FLAGS = {
    '--type', '--teacher_model_path_or_name', '--student_model_path_or_name',
    '--student_template', '--out_model_path', '--default_prompts_file_name', '--epochs',
    '--num', '--max_new_tokens', '--temperature', '--top_p', '--seed', '--min_words',
    '--max_words', '--data_path', '--lambda_kd', '--tau', '--merge_lora',
}


class DummyTrainer:
    def __init__(self, model=None, args=None, train_dataset=None, tokenizer=None):
        pass


class DummyTrainerNew:
    def __init__(self, model=None, args=None, train_dataset=None, processing_class=None):
        pass


class LlmDistillationTest(unittest.TestCase):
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
        self.assertEqual(args.type, 'HardDistillation')
        self.assertEqual(args.epochs, 10)
        self.assertEqual(args.num, 30)
        self.assertEqual(args.min_words, 16)
        self.assertEqual(args.max_words, 4096)
        self.assertEqual(args.lambda_kd, 0.5)
        self.assertEqual(args.tau, 2.0)
        self.assertFalse(args.merge_lora)

    def test_count_words_mixed(self):
        self.assertEqual(start.count_words('hello world'), 2)
        self.assertEqual(start.count_words('你好世界'), 4)
        self.assertEqual(start.count_words('你好 hello 123'), 4)

    def test_filter_samples(self):
        pairs = [('p1', 'short'), ('p2', 'word ' * 20), ('p3', 'x' * 0)]
        kept = start.filter_generated_samples(pairs, min_words=10, max_words=100)
        self.assertEqual([p[0] for p in kept], ['p2'])

    def test_load_prompt_lines(self):
        tmp = tempfile.mkdtemp(prefix='distill_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, 'prompts.txt')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('prompt one\n')
            handle.write(json.dumps({'prompt': 'prompt two'}) + '\n')
        self.assertEqual(start.load_prompt_lines(path), ['prompt one', 'prompt two'])
        with self.assertRaises(FileNotFoundError):
            start.load_prompt_lines(os.path.join(tmp, 'missing.txt'))

    def test_load_jsonl_dataset(self):
        tmp = tempfile.mkdtemp(prefix='distill_ds_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, 'data.jsonl')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps({'prompt': 'q', 'response': 'a'}) + '\n')
            handle.write(json.dumps({'instruction': 'i', 'output': 'o'}) + '\n')
        rows = start.load_jsonl_dataset(path)
        self.assertEqual(rows[0], {'prompt': 'q', 'response': 'a'})
        self.assertEqual(rows[1], {'prompt': 'i', 'response': 'o'})

    def test_generation_and_trainer_configs(self):
        args = start.build_parser().parse_args([
            '--out_model_path', '/tmp/out', '--max_new_tokens', '512',
            '--lambda_kd', '0.3', '--tau', '3.0',
        ])
        gen = start.build_generation_kwargs(args)
        self.assertEqual(gen['max_new_tokens'], 512)
        self.assertTrue(gen['do_sample'])
        gkd = start.build_gkd_config_kwargs(args)
        self.assertEqual(gkd['lmbda'], 0.3)
        self.assertEqual(gkd['temperature'], 3.0)
        self.assertEqual(gkd['output_dir'], '/tmp/out')
        self.assertEqual(start.build_lora_config()['r'], 8)

    def test_trainer_tokenizer_kwargs_compat(self):
        tok = object()
        self.assertEqual(start.trainer_tokenizer_kwargs(DummyTrainer, tok), {'tokenizer': tok})
        self.assertEqual(start.trainer_tokenizer_kwargs(DummyTrainerNew, tok),
                         {'processing_class': tok})


if __name__ == '__main__':
    unittest.main()
