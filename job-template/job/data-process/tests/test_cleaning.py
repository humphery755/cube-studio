import unittest

import pandas as pd

from processors import REGISTRY
from test_launcher import _args


def run_processor(name, df, **kwargs):
    args = _args(**kwargs)
    outputs = REGISTRY[name](args, [df])
    assert list(outputs) == ['output.csv'], outputs
    return outputs['output.csv']


class CleaningTest(unittest.TestCase):
    def test_drop_duplicates_keep_none(self):
        df = pd.DataFrame({'a': [1, 1, 2], 'b': ['x', 'x', 'y']})
        out = run_processor('drop_duplicates', df, keep='none')
        self.assertEqual(list(out['a']), [2])  # 全部重复的行都删除
        out_first = run_processor('drop_duplicates', df, keep='first')
        self.assertEqual(list(out_first['a']), [1, 2])

    def test_drop_high_missing_threshold_strict(self):
        df = pd.DataFrame({'ok': [1, 2], 'half': [1.0, None]})
        # 缺失率 0.5、阈值 0.5：严格大于才删 → 保留
        out = run_processor('drop_high_missing', df, threshold=0.5)
        self.assertEqual(list(out.columns), ['ok', 'half'])
        out2 = run_processor('drop_high_missing', df, threshold=0.4)
        self.assertEqual(list(out2.columns), ['ok'])

    def test_drop_stablize_single_value_ratio(self):
        df = pd.DataFrame({'stable': [1, 1, 1, 2], 'varied': [1, 2, 3, 4]})
        # stable 单一值占比 3/4 = 0.75 < 0.95 保留；把阈值调到 0.7 才删
        out = run_processor('drop_stablize', df, threshold=0.95)
        self.assertEqual(list(out.columns), ['stable', 'varied'])
        out2 = run_processor('drop_stablize', df, threshold=0.7)
        self.assertEqual(list(out2.columns), ['varied'])

    def test_fill_missing_mean_and_constant_requires_value(self):
        df = pd.DataFrame({'n': [1.0, None, 3.0], 's': [None, 'x', None]})
        out = run_processor('fill_missing', df, strategy='mean', columns='n')
        self.assertEqual(list(out['n']), [1.0, 2.0, 3.0])  # 缺失位被均值 2.0 填充
        # strategy=constant 必须给 fill_value
        with self.assertRaises(ValueError):
            run_processor('fill_missing', df, strategy='constant')
        out2 = run_processor('fill_missing', df, strategy='constant', fill_value='默认')
        self.assertEqual(list(out2['s']), ['默认', 'x', '默认'])
        # mean 作用于非数值列 → 明确报错
        with self.assertRaises(ValueError):
            run_processor('fill_missing', df, strategy='mean', columns='s')

    def test_outlier_detection_zscore_remove_and_clip(self):
        df = pd.DataFrame({'v': [10.0] * 9 + [100.0]})
        out = run_processor('outlier_detection', df, method='zscore', threshold=2.0, action='remove')
        self.assertEqual(list(out['v']), [10.0] * 9)
        clipped = run_processor('outlier_detection', df, method='zscore', threshold=2.0, action='clip')
        self.assertEqual(len(clipped), 10)
        self.assertLess(clipped['v'].iloc[-1], 100.0)  # 被收拢到均值+k·标准差
        self.assertEqual(list(clipped['v'])[:9], [10.0] * 9)

    def test_outlier_detection_iqr_default_threshold(self):
        df = pd.DataFrame({'v': [10.0, 11.0, 12.0, 13.0, 1000.0]})
        out = run_processor('outlier_detection', df, method='iqr', action='remove')
        self.assertEqual(list(out['v']), [10.0, 11.0, 12.0, 13.0])

    def test_outlier_detection_flag_adds_column(self):
        df = pd.DataFrame({'v': [10.0] * 9 + [100.0]})
        out = run_processor('outlier_detection', df, method='zscore', threshold=2.0, action='flag')
        self.assertIn('is_outlier', out.columns)
        self.assertEqual(list(out['is_outlier']), [0] * 9 + [1])
        self.assertEqual(len(out), 10)


if __name__ == '__main__':
    unittest.main()
