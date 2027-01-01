"""ESMM 全空间多任务模型 规格与参数构造纯函数测试（不依赖 torch / torch-rechub）。"""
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


class EsmmSpecTest(unittest.TestCase):
    def test_identity_and_upstream_metadata(self):
        self.assertEqual(spec.MODEL_NAME, 'esmm')
        self.assertEqual(spec.FAMILY, 'multi_task')
        self.assertEqual(spec.UPSTREAM_LICENSE, 'MIT')
        self.assertIn('torch-rechub', spec.UPSTREAM_LIBRARY)
        self.assertEqual(spec.SUPPORTED_MODES, ('train', 'evaluate', 'predict'))

    def test_default_args_build_model_params(self):
        args = parse([])
        params = spec.build_model_params(args)
        self.assertIsInstance(params, dict)
        self.assertTrue(params)
        self.assertEqual(params['cvr_params']['dims'], [16, 8])
        self.assertEqual(params['ctr_params']['dims'], [16, 8])
        self.assertEqual(params['cvr_params']['activation'], 'relu')

    def test_invalid_dims_raise(self):
        args = parse(['--tower_dims', '16,abc'])
        with self.assertRaises(ValueError):
            spec.build_model_params(args)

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

    def test_esmm_requires_three_labels(self):
        args = parse(['--dataset_path', 'a.csv', '--output_dir', 'o', '--label_cols', 'a,b'])
        with self.assertRaises(ValueError):
            spec.build_model_params(args)

    def test_default_labels_are_three(self):
        args = parse([])
        self.assertEqual(args.label_cols, 'cvr_label,ctr_label,ctcvr_label')

if __name__ == '__main__':
    unittest.main()
