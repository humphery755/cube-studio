# -*- coding: utf-8 -*-
"""aigc 算子测试（参数构造与批切分，不依赖 torch/diffusers）。

运行：cd job-template && PYTHONPATH=job/aigc ../.venv/bin/python -m unittest discover -s job/aigc/tests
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
    '--model_path', '--prompt', '--negative_prompt', '--output_dir', '--num_images',
    '--width', '--height', '--num_inference_steps', '--guidance_scale', '--seed',
    '--batch_size', '--scheduler', '--dtype', '--device', '--image_format',
}


class AigcTest(unittest.TestCase):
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
        self.assertEqual(args.num_images, 4)
        self.assertEqual(args.width, 1024)
        self.assertEqual(args.num_inference_steps, 30)
        self.assertEqual(args.seed, -1)
        self.assertEqual(args.image_format, 'png')

    def test_batch_plan(self):
        self.assertEqual(start.batch_plan(10, 4), [4, 4, 2])
        self.assertEqual(start.batch_plan(3, 5), [3])
        with self.assertRaises(ValueError):
            start.batch_plan(0, 1)
        with self.assertRaises(ValueError):
            start.batch_plan(4, 0)

    def test_pipeline_kwargs(self):
        args = start.build_parser().parse_args([
            '--prompt', 'a cat', '--negative_prompt', 'blurry', '--guidance_scale', '5.0',
        ])
        kwargs = start.build_pipeline_kwargs(args)
        self.assertEqual(kwargs['prompt'], 'a cat')
        self.assertEqual(kwargs['negative_prompt'], 'blurry')
        self.assertEqual(kwargs['guidance_scale'], 5.0)
        args2 = start.build_parser().parse_args(['--prompt', 'a dog'])
        self.assertNotIn('negative_prompt', start.build_pipeline_kwargs(args2))

    def test_seed_and_naming(self):
        self.assertEqual(start.resolve_seed(42), 42)
        random_seed = start.resolve_seed(-1)
        self.assertGreaterEqual(random_seed, 0)
        self.assertEqual(start.output_filename(42, 3, 'png'), 'image_42_003.png')
        self.assertEqual(start.batch_seed(42, 4), 46)
        self.assertIn('euler', start.SCHEDULER_CLASSES)


if __name__ == '__main__':
    unittest.main()
