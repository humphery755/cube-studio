# -*- coding: utf-8 -*-
"""llm-quantization 算子测试（参数映射与命令构造，不依赖 torch/gptqmodel/awq）。

运行：cd job-template && PYTHONPATH=job/llm-quantization ../.venv/bin/python -m unittest discover -s job/llm-quantization/tests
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
    '--job', '--model_path', '--quantization', '--output_dir', '--group_size',
    '--num_samples', '--trust_remote_code',
}


class LlmQuantizationTest(unittest.TestCase):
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
        self.assertEqual(args.job, 'hf_quantize')
        self.assertEqual(args.quantization, '4bit')
        self.assertEqual(args.group_size, 128)

    def test_resolve_bits(self):
        self.assertEqual(start.resolve_bits('4bit'), 4)
        self.assertEqual(start.resolve_bits('8bit'), 8)
        self.assertEqual(start.resolve_bits('3'), 3)
        with self.assertRaises(ValueError):
            start.resolve_bits('q4_K_M')

    def test_awq_config_only_4bit(self):
        args = start.build_parser().parse_args(['--model_path', '/m', '--group_size', '64'])
        cfg = start.build_awq_quant_config(args, 4)
        self.assertEqual(cfg['w_bit'], 4)
        self.assertEqual(cfg['q_group_size'], 64)
        self.assertEqual(cfg['version'], 'GEMM')
        with self.assertRaises(ValueError):
            start.build_awq_quant_config(args, 8)

    def test_compressor_scheme(self):
        self.assertEqual(start.resolve_compressor_scheme('4bit'), 'W4A16')
        self.assertEqual(start.resolve_compressor_scheme('8bit'), 'W8A8')
        with self.assertRaises(ValueError):
            start.resolve_compressor_scheme('2bit')

    def test_gguf_command(self):
        args = start.build_parser().parse_args([
            '--job', 'gguf', '--model_path', '/models/qwen', '--quantization', 'q4_K_M',
            '--output_dir', '/tmp/out',
        ])
        cmd = start.build_gguf_command(args)
        self.assertTrue(cmd[1].endswith('convert_hf_to_gguf.py'))
        self.assertIn('/models/qwen', cmd)
        self.assertEqual(cmd[cmd.index('--outtype') + 1], 'q4_K_M')
        self.assertTrue(cmd[cmd.index('--outfile') + 1].endswith('model-q4_k_m.gguf'))
        bad = start.build_parser().parse_args([
            '--job', 'gguf', '--model_path', '/m', '--quantization', '4bit',
        ])
        with self.assertRaises(ValueError):
            start.build_gguf_command(bad)

    def test_select_calibration_texts(self):
        rows = ['short', 'x' * 200, None, 'y' * 150]
        texts = start.select_calibration_texts(rows, 4)
        self.assertEqual(len(texts), 4)
        self.assertTrue(all(len(t) > 100 for t in texts))
        fallback = start.select_calibration_texts(['short'], 6)
        self.assertEqual(len(fallback), 6)


if __name__ == '__main__':
    unittest.main()
