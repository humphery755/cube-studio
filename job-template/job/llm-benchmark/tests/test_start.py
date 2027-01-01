# -*- coding: utf-8 -*-
"""llm-benchmark 算子测试（optimum-benchmark 适配层，不依赖 torch/bitsandbytes 安装）。

运行：cd job-template && PYTHONPATH=job/llm-benchmark ../.venv/bin/python -m unittest discover -s job/llm-benchmark/tests
"""
import ast
import csv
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
    '--model_path', '--output_dir', '--prompts_path', '--quantization', '--dtype',
    '--batch_size', '--iterations', '--max_new_tokens', '--input_length', '--device',
    '--trust_remote_code',
}

SAMPLE_REPORT = {
    'generate': {
        'latency': {'mean': 2.0, 'p50': 1.9, 'p95': 2.5, 'p99': 2.8},
        'memory': {'max_ram': 1024.0, 'max_global_vram': 8192.0, 'max_process_vram': 7000.0},
    },
    'decode': {'throughput': {'value': 128.5, 'unit': 'tokens/s'}},
    'prefill': {'latency': {'mean': 0.5}},
    'load_model': {'memory': {'max_ram': 900.0}},
}


class LlmBenchmarkTest(unittest.TestCase):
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
        self.assertEqual(args.quantization, 'none')
        self.assertEqual(args.dtype, 'float16')
        self.assertEqual(args.batch_size, 1)
        self.assertEqual(args.iterations, 20)
        self.assertEqual(args.max_new_tokens, 128)
        self.assertEqual(args.input_length, 512)

    def test_quantizations(self):
        self.assertEqual(start.parse_quantizations('none,4bit,8bit'), ['none', '4bit', '8bit'])
        with self.assertRaises(ValueError):
            start.parse_quantizations('fp8')

    def test_build_config_none(self):
        args = start.build_parser().parse_args(['--batch_size', '4', '--iterations', '10'])
        cfg = start.build_benchmark_config(args, '/models/qwen', 'none', 4)
        self.assertEqual(cfg['backend']['model'], '/models/qwen')
        self.assertEqual(cfg['backend']['torch_dtype'], 'float16')
        self.assertNotIn('quantization_config', cfg['backend'])
        self.assertEqual(cfg['scenario']['iterations'], 10)
        self.assertEqual(cfg['scenario']['input_shapes']['batch_size'], 4)
        self.assertEqual(cfg['scenario']['generate_kwargs']['max_new_tokens'], 128)
        self.assertEqual(cfg['prompt_count'], 4)

    def test_build_config_4bit_and_8bit(self):
        args = start.build_parser().parse_args([])
        cfg4 = start.build_benchmark_config(args, '/m', '4bit', 4)
        self.assertTrue(cfg4['backend']['quantization_config']['load_in_4bit'])
        cfg8 = start.build_benchmark_config(args, '/m', '8bit', 4)
        self.assertTrue(cfg8['backend']['quantization_config']['load_in_8bit'])
        self.assertFalse(cfg8['backend']['quantization_config']['load_in_4bit'])

    def test_normalize_report(self):
        row = start.normalize_report(SAMPLE_REPORT, '/models/qwen', '4bit', batch_size=2)
        self.assertEqual(row['tokens_per_second'], 128.5)
        self.assertAlmostEqual(row['requests_per_second'], 1.0)
        self.assertEqual(row['latency_p95_s'], 2.5)
        self.assertEqual(row['max_global_vram_mb'], 8192.0)
        self.assertEqual(row['prefill_latency_mean_s'], 0.5)

    def test_write_reports(self):
        tmp = tempfile.mkdtemp(prefix='bench_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        rows = [
            start.normalize_report(SAMPLE_REPORT, '/models/qwen', 'none', 1),
            start.normalize_report(SAMPLE_REPORT, '/models/qwen', '4bit', 1),
        ]
        summary = start.write_reports(tmp, rows)
        self.assertIn('/models/qwen', summary)
        self.assertIn('4bit', summary['/models/qwen'])
        for name in ('summary.json', 'summary_zh.json', 'throughput_tokens.csv',
                     'throughput_requests.csv', 'latency.csv', 'memory.csv',
                     'summary_metrics_detail.csv'):
            self.assertTrue(os.path.isfile(os.path.join(tmp, name)), name)
        with open(os.path.join(tmp, 'throughput_tokens.csv'), encoding='utf-8') as handle:
            table = list(csv.reader(handle))
        self.assertEqual(table[0], ['metric', '/models/qwen/none', '/models/qwen/4bit'])

    def test_load_prompts(self):
        self.assertEqual(len(start.load_prompts('')), 4)
        tmp = tempfile.mkdtemp(prefix='prompts_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, 'p.txt')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('hello\nworld\n')
        self.assertEqual(start.load_prompts(path), ['hello', 'world'])
        with self.assertRaises(FileNotFoundError):
            start.load_prompts(os.path.join(tmp, 'missing.txt'))


if __name__ == '__main__':
    unittest.main()
