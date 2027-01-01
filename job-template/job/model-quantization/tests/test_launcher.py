# -*- coding: utf-8 -*-
"""model-quantization 算子测试（参数映射与命令构造，不依赖重型库）。

运行：cd job-template && PYTHONPATH=job/model-quantization ../.venv/bin/python -m unittest discover -s job/model-quantization/tests
"""
import ast
import os
import sys
import tempfile
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import launcher  # noqa: E402

EXPECTED_FLAGS = {
    '--model_path', '--output_dir', '--method', '--bits', '--group_size', '--dataset',
    '--num_samples', '--seq_len', '--trust_remote_code', '--gguf_outtype', '--device',
}


class ModelQuantizationTest(unittest.TestCase):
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
        self.assertEqual(args.method, 'gptq')
        self.assertEqual(args.bits, '4')
        self.assertEqual(args.seq_len, 2048)

    def test_awq_config(self):
        args = launcher.build_parser().parse_args(['--bits', '4', '--group_size', '32'])
        cfg = launcher.build_awq_config(args)
        self.assertEqual(cfg['w_bit'], 4)
        self.assertEqual(cfg['q_group_size'], 32)
        bad = launcher.build_parser().parse_args(['--bits', '8'])
        with self.assertRaises(ValueError):
            launcher.build_awq_config(bad)

    def test_compressor_recipe(self):
        self.assertEqual(launcher.resolve_compressor_recipe('fp8', '4'),
                         ('QuantizationModifier', 'FP8'))
        self.assertEqual(launcher.resolve_compressor_recipe('int8', '8'),
                         ('QuantizationModifier', 'W8A8'))
        self.assertEqual(launcher.resolve_compressor_recipe('rtn', '4'),
                         ('QuantizationModifier', 'W4A16'))
        self.assertEqual(launcher.resolve_compressor_recipe('rtn', '8'),
                         ('QuantizationModifier', 'W8A16'))
        with self.assertRaises(ValueError):
            launcher.resolve_compressor_recipe('rtn', '2')

    def test_gguf_command(self):
        args = launcher.build_parser().parse_args([
            '--method', 'gguf', '--model_path', '/m', '--gguf_outtype', 'q8_0',
            '--output_dir', '/tmp/out',
        ])
        cmd = launcher.build_gguf_command(args)
        self.assertTrue(cmd[1].endswith('convert_hf_to_gguf.py'))
        self.assertEqual(cmd[cmd.index('--outtype') + 1], 'q8_0')
        self.assertTrue(cmd[cmd.index('--outfile') + 1].endswith('model-q8_0.gguf'))

    def test_local_dataset(self):
        tmp = tempfile.mkdtemp(prefix='mq_ds_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        path = os.path.join(tmp, 'calib.txt')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('x' * 200 + '\n' + 'y' * 200 + '\n')
        texts = launcher.load_local_dataset(path, 4)
        self.assertEqual(len(texts), 4)
        with self.assertRaises(FileNotFoundError):
            launcher.load_local_dataset(os.path.join(tmp, 'missing.txt'), 2)

    def test_select_calibration_fallback(self):
        texts = launcher.select_calibration_texts(['tiny'], 3)
        self.assertEqual(len(texts), 3)


if __name__ == '__main__':
    unittest.main()
