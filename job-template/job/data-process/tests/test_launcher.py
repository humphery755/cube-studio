import os
import shutil
import tempfile
import unittest

import pandas as pd

import launcher
from processors import REGISTRY


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='data_process_launcher_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.input_csv = os.path.join(self.tmp, 'in.csv')
        pd.DataFrame({'a': [1, 1, 2], 'b': ['x', 'x', 'y']}).to_csv(self.input_csv, index=False)

    def test_launcher_rejects_unknown_process_type(self):
        with self.assertRaises(ValueError):
            launcher.run(_args(process_type='no_such_type', input=[self.input_csv], output='o.csv'))

    def test_launcher_dispatches_and_writes_output(self):
        output = os.path.join(self.tmp, 'out/result.csv')
        code = launcher.main([
            '--process_type', 'drop_duplicates',
            '--input', self.input_csv,
            '--output', output,
        ])
        self.assertEqual(code, 0)
        df = pd.read_csv(output)
        self.assertEqual(len(df), 2)  # 重复行已去除
        self.assertEqual(list(df['a']), [1, 2])

    def test_main_returns_nonzero_on_error(self):
        output = os.path.join(self.tmp, 'bad.csv')
        code = launcher.main([
            '--process_type', 'drop_duplicates',
            '--input', self.input_csv,
            '--output', output,
            '--subset', 'nope',  # 列不存在 → 报错退出
        ])
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(output))

    def test_registry_contains_cleaning_operators(self):
        for name in ('drop_duplicates', 'drop_high_missing', 'drop_stablize', 'fill_missing', 'outlier_detection'):
            self.assertIn(name, REGISTRY)


def _args(**kwargs):
    import argparse
    defaults = dict(
        process_type='drop_duplicates', input=['in.csv'], output='o.csv',
        subset=None, keep='first', threshold=None, columns=None, strategy='mean',
        fill_value=None, drop_first=False, max_categories=20, method=None, action='remove',
        n_components=2, whiten=False, expressions=None, label=None, metrics=None,
        on=None, how='inner', mode='union', sql=None, by=None, ascending=True,
        na_position='last', operation='add_index', name='index', n_features=16,
        stat='freq', dtype=None, func=None, window=3, degree=2, delimiter=None,
        test_size=0.2, n=None, frac=None, random_state=42, n_bins=5,
        dct_type=None, inverse=False, norm=None,
    )
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)


if __name__ == '__main__':
    unittest.main()
