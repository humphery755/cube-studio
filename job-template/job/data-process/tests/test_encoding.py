import unittest

import pandas as pd

from processors import REGISTRY
from test_launcher import _args


def run_processor(name, df, dfs=None, **kwargs):
    args = _args(**kwargs)
    outputs = REGISTRY[name](args, dfs if dfs is not None else [df])
    assert list(outputs) == ['output.csv'], outputs
    return outputs['output.csv']


class EncodingTest(unittest.TestCase):
    def test_one_hot_expands_and_drop_first(self):
        df = pd.DataFrame({'s': ['m', 'f', 'm'], 'n': [1, 2, 3]})
        out = run_processor('one_hot', df, columns='s')
        self.assertIn('s_m', out.columns)
        self.assertIn('s_f', out.columns)
        self.assertEqual(list(out['s_m']), [1, 0, 1])
        out2 = run_processor('one_hot', df, columns='s', drop_first=True)
        self.assertIn('s_m', out2.columns)
        self.assertNotIn('s_f', out2.columns)

    def test_one_hot_requires_columns(self):
        df = pd.DataFrame({'s': ['m']})
        with self.assertRaises(ValueError):
            run_processor('one_hot', df)

    def test_one_hot_max_categories_raises(self):
        df = pd.DataFrame({'s': [str(i) for i in range(21)]})
        with self.assertRaises(ValueError) as ctx:
            run_processor('one_hot', df, columns='s')
        self.assertIn('s', str(ctx.exception))

    def test_objective_process_hash(self):
        df = pd.DataFrame({'s': ['a', 'b', 'c'], 'keep': [1, 2, 3]})
        out = run_processor('objective_process', df, method='hash', columns='s', n_features=4)
        hash_cols = [c for c in out.columns if c.startswith('hash_s_')]
        self.assertEqual(len(hash_cols), 4)
        self.assertIn('keep', out.columns)
        self.assertNotIn('s', out.columns)

    def test_objective_process_stat_freq(self):
        df = pd.DataFrame({'s': ['m', 'm', 'f']})
        out = run_processor('objective_process', df, method='stat', stat='freq', columns='s')
        self.assertEqual(list(out['s']), [2.0 / 3, 2.0 / 3, 1.0 / 3])

    def test_objective_process_stat_mean_requires_label(self):
        df = pd.DataFrame({'s': ['m', 'f'], 'y': [1, 3]})
        with self.assertRaises(ValueError):
            run_processor('objective_process', df, method='stat', stat='mean', columns='s')
        out = run_processor('objective_process', df, method='stat', stat='mean', columns='s', label='y')
        self.assertEqual(list(out['s']), [1.0, 3.0])  # 类别替换为目标均值


if __name__ == '__main__':
    unittest.main()
