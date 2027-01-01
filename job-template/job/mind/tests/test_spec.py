"""MIND 多兴趣动态路由召回 规格与参数构造纯函数测试（不依赖 torch / torch-rechub）。"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_OP_DIR = os.path.dirname(_DIR)
for _path in (os.path.dirname(_OP_DIR), _OP_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import launcher
import spec


def parse(argv):
    return launcher.build_parser().parse_args(argv)


class MindSpecTest(unittest.TestCase):
    def test_identity_and_upstream_metadata(self):
        self.assertEqual(spec.MODEL_NAME, 'mind')
        self.assertEqual(spec.FAMILY, 'matching')
        self.assertEqual(spec.UPSTREAM_LICENSE, 'MIT')
        self.assertIn('torch-rechub', spec.UPSTREAM_LIBRARY)
        self.assertEqual(spec.SUPPORTED_MODES, ('train', 'evaluate', 'predict'))

    def test_default_args_build_model_params(self):
        args = parse([])
        params = spec.build_model_params(args)
        self.assertIsInstance(params, dict)
        self.assertTrue(params)
        self.assertEqual(params['interest_num'], 4)
        self.assertEqual(params['max_length'], 50)
        self.assertFalse(params['dynamic_interest'])

    def test_invalid_dims_raise(self):
        args = parse(['--dataset_path', 'a.csv', '--output_dir', 'o', '--temperature', '0'])
        with self.assertRaises(ValueError):
            spec.validate_args(args)

    def test_validate_args_requires_dataset_and_output(self):
        args = parse(['--dataset_path', '', '--output_dir', ''])
        with self.assertRaises(ValueError):
            spec.validate_args(args)

    def test_validate_args_rejects_unsupported_mode(self):
        args = parse([])
        args.mode = 'search'
        with self.assertRaises(ValueError):
            spec.validate_args(args)

    def test_validate_args_rejects_wrong_model_name(self):
        args = parse([])
        args.model_name = 'not_this_model'
        with self.assertRaises(ValueError):
            spec.validate_args(args)

    def test_rejects_in_batch_neg(self):
        args = parse(['--dataset_path', 'a.csv', '--output_dir', 'o', '--in_batch_neg'])
        with self.assertRaises(ValueError):
            spec.validate_args(args)

    def test_dynamic_interest_flag(self):
        args = parse(['--dynamic_interest'])
        self.assertTrue(spec.build_model_params(args)['dynamic_interest'])

if __name__ == '__main__':
    unittest.main()
