"""mmoe 算子 极小数据冒烟测试：仅在安装 torch / torch-rechub 的镜像环境中执行，本地自动 skip。"""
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
class MmoeSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='mmoe_smoke_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.csv = os.path.join(self.tmp, 'data.csv')
        self.out = os.path.join(self.tmp, 'out')
        write_csv(self.csv, ['user_id', 'item_id', 'price', 'cvr_label', 'ctr_label'], [['u0', 'i0', 0.0, 0, 0], ['u1', 'i1', 0.5, 1, 0], ['u2', 'i2', 1.0, 0, 1], ['u3', 'i3', 1.5, 1, 1], ['u0', 'i4', 2.0, 0, 0], ['u1', 'i5', 2.5, 1, 0], ['u2', 'i0', 3.0, 0, 1], ['u3', 'i1', 3.5, 1, 1], ['u0', 'i2', 4.0, 0, 0], ['u1', 'i3', 4.5, 1, 0], ['u2', 'i4', 5.0, 0, 1], ['u3', 'i5', 5.5, 1, 1], ['u0', 'i0', 6.0, 0, 0], ['u1', 'i1', 6.5, 1, 0], ['u2', 'i2', 7.0, 0, 1], ['u3', 'i3', 7.5, 1, 1], ['u0', 'i4', 8.0, 0, 0], ['u1', 'i5', 8.5, 1, 0], ['u2', 'i0', 9.0, 0, 1], ['u3', 'i1', 9.5, 1, 1], ['u0', 'i2', 10.0, 0, 0], ['u1', 'i3', 10.5, 1, 0], ['u2', 'i4', 11.0, 0, 1], ['u3', 'i5', 11.5, 1, 1], ['u0', 'i0', 12.0, 0, 0], ['u1', 'i1', 12.5, 1, 0], ['u2', 'i2', 13.0, 0, 1], ['u3', 'i3', 13.5, 1, 1], ['u0', 'i4', 14.0, 0, 0], ['u1', 'i5', 14.5, 1, 0], ['u2', 'i0', 15.0, 0, 1], ['u3', 'i1', 15.5, 1, 1], ['u0', 'i2', 16.0, 0, 0], ['u1', 'i3', 16.5, 1, 0], ['u2', 'i4', 17.0, 0, 1], ['u3', 'i5', 17.5, 1, 1], ['u0', 'i0', 18.0, 0, 0], ['u1', 'i1', 18.5, 1, 0], ['u2', 'i2', 19.0, 0, 1], ['u3', 'i3', 19.5, 1, 1], ['u0', 'i4', 20.0, 0, 0], ['u1', 'i5', 20.5, 1, 0], ['u2', 'i0', 21.0, 0, 1], ['u3', 'i1', 21.5, 1, 1], ['u0', 'i2', 22.0, 0, 0], ['u1', 'i3', 22.5, 1, 0], ['u2', 'i4', 23.0, 0, 1], ['u3', 'i5', 23.5, 1, 1]])

    def test_train_evaluate_predict(self):
        base = ['--model_name', 'mmoe', '--dataset_path', self.csv, '--output_dir', self.out,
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
