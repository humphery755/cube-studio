"""esmm 算子 极小数据冒烟测试：仅在安装 torch / torch-rechub 的镜像环境中执行，本地自动 skip。"""
import csv
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_OP_DIR = os.path.dirname(_DIR)
for _path in (os.path.dirname(_OP_DIR), _OP_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import launcher

HAS_TORCH = importlib.util.find_spec('torch') is not None and importlib.util.find_spec('torch_rechub') is not None


def write_csv(path, header, rows):
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


@unittest.skipUnless(HAS_TORCH, '需要 torch 与 torch-rechub（在算子镜像内运行）')
class EsmmSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='esmm_smoke_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.csv = os.path.join(self.tmp, 'data.csv')
        self.out = os.path.join(self.tmp, 'out')
        write_csv(self.csv, ['user_id', 'item_id', 'cate', 'cvr_label', 'ctr_label', 'ctcvr_label'], [['u0', 'i0', 'c0', 0, 0, 0], ['u1', 'i1', 'c1', 1, 0, 0], ['u2', 'i2', 'c2', 0, 1, 0], ['u3', 'i3', 'c0', 1, 1, 1], ['u0', 'i4', 'c1', 0, 0, 0], ['u1', 'i5', 'c2', 1, 0, 0], ['u2', 'i0', 'c0', 0, 1, 0], ['u3', 'i1', 'c1', 1, 1, 1], ['u0', 'i2', 'c2', 0, 0, 0], ['u1', 'i3', 'c0', 1, 0, 0], ['u2', 'i4', 'c1', 0, 1, 0], ['u3', 'i5', 'c2', 1, 1, 1], ['u0', 'i0', 'c0', 0, 0, 0], ['u1', 'i1', 'c1', 1, 0, 0], ['u2', 'i2', 'c2', 0, 1, 0], ['u3', 'i3', 'c0', 1, 1, 1], ['u0', 'i4', 'c1', 0, 0, 0], ['u1', 'i5', 'c2', 1, 0, 0], ['u2', 'i0', 'c0', 0, 1, 0], ['u3', 'i1', 'c1', 1, 1, 1], ['u0', 'i2', 'c2', 0, 0, 0], ['u1', 'i3', 'c0', 1, 0, 0], ['u2', 'i4', 'c1', 0, 1, 0], ['u3', 'i5', 'c2', 1, 1, 1], ['u0', 'i0', 'c0', 0, 0, 0], ['u1', 'i1', 'c1', 1, 0, 0], ['u2', 'i2', 'c2', 0, 1, 0], ['u3', 'i3', 'c0', 1, 1, 1], ['u0', 'i4', 'c1', 0, 0, 0], ['u1', 'i5', 'c2', 1, 0, 0], ['u2', 'i0', 'c0', 0, 1, 0], ['u3', 'i1', 'c1', 1, 1, 1], ['u0', 'i2', 'c2', 0, 0, 0], ['u1', 'i3', 'c0', 1, 0, 0], ['u2', 'i4', 'c1', 0, 1, 0], ['u3', 'i5', 'c2', 1, 1, 1], ['u0', 'i0', 'c0', 0, 0, 0], ['u1', 'i1', 'c1', 1, 0, 0], ['u2', 'i2', 'c2', 0, 1, 0], ['u3', 'i3', 'c0', 1, 1, 1], ['u0', 'i4', 'c1', 0, 0, 0], ['u1', 'i5', 'c2', 1, 0, 0], ['u2', 'i0', 'c0', 0, 1, 0], ['u3', 'i1', 'c1', 1, 1, 1], ['u0', 'i2', 'c2', 0, 0, 0], ['u1', 'i3', 'c0', 1, 0, 0], ['u2', 'i4', 'c1', 0, 1, 0], ['u3', 'i5', 'c2', 1, 1, 1]])

    def test_train_evaluate_predict(self):
        base = ['--model_name', 'esmm', '--dataset_path', self.csv, '--output_dir', self.out,
                '--epochs', '1', '--batch_size', '8', '--embedding_dim', '8',
                '--hidden_dims', '16', '--test_size', '0.25', '--seed', '2022']
        self.assertEqual(launcher.main(['--mode', 'train'] + base + []), 0)
        self.assertTrue(os.path.isdir(self.out))
        self.assertTrue(any(f.endswith('.pth') for f in os.listdir(self.out)))
        self.assertTrue(os.path.isfile(os.path.join(self.out, 'metrics.json')))
        self.assertEqual(launcher.main(['--mode', 'evaluate'] + base), 0)
        self.assertEqual(launcher.main(['--mode', 'predict'] + base), 0)
        pred = os.path.join(self.out, 'predictions.csv')
        self.assertTrue(os.path.isfile(pred))
        with open(pred, encoding='utf-8') as handle:
            self.assertGreaterEqual(len(handle.readlines()), 2)


if __name__ == '__main__':
    unittest.main()
