import os
import unittest

import pandas as pd

from processors import REGISTRY
from test_launcher import _args

# myapp/example/pipeline/feature-process/data-test1.csv（银行营销样例，4120 行，含标签 y）
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
DATA_TEST1 = os.path.join(REPO_ROOT, 'myapp', 'example', 'pipeline', 'feature-process', 'data-test1.csv')


def run_processor(name, df, **kwargs):
    args = _args(**kwargs)
    outputs = REGISTRY[name](args, [df])
    assert list(outputs) == ['output.csv'], outputs
    return outputs['output.csv']


class StatsTest(unittest.TestCase):
    def test_calculate_metric_columns_layout(self):
        df = pd.DataFrame({'n': [1.0, 2.0, None], 's': ['x', 'y', 'z']})
        out = run_processor('calculate_metric', df)
        self.assertEqual(
            list(out.columns),
            ['column', 'dtype', 'count', 'missing', 'missing_rate', 'nunique',
             'mean', 'std', 'min', 'q25', 'median', 'q75', 'max'],
        )
        self.assertEqual(list(out['column']), ['n', 's'])
        row_n = out[out['column'] == 'n'].iloc[0]
        self.assertEqual(row_n['count'], 2)
        self.assertEqual(row_n['missing'], 1)
        self.assertEqual(row_n['mean'], 1.5)
        row_s = out[out['column'] == 's'].iloc[0]
        self.assertTrue(pd.isna(row_s['mean']))

    def test_calculate_correlation_pearson_value(self):
        df = pd.DataFrame({'a': [1.0, 2.0, 3.0], 'b': [2.0, 4.0, 6.0]})
        out = run_processor('calculate_correlation', df, method='pearson')
        self.assertEqual(list(out.columns), ['column', 'a', 'b'])
        self.assertAlmostEqual(float(out.loc[out['column'] == 'a', 'b'].iloc[0]), 1.0)
        with self.assertRaises(ValueError):
            run_processor('calculate_correlation', df, method='nope')

    def test_feature_importance_rf_and_iv(self):
        df = pd.read_csv(DATA_TEST1).head(200)
        out = run_processor('feature_importance', df, label='y', method='random_forest', metrics='iv')
        self.assertIn('feature', out.columns)
        self.assertIn('importance', out.columns)
        self.assertIn('iv', out.columns)
        self.assertNotIn('y', list(out['feature']))
        # 重要性按降序排列
        importances = list(out['importance'])
        self.assertEqual(importances, sorted(importances, reverse=True))
        self.assertTrue(any(float(v) > 0 for v in out['iv']))

    def test_feature_importance_regression_task_auto(self):
        df = pd.read_csv(DATA_TEST1).head(120)
        # duration 为连续数值且唯一值多 → 自动按回归处理
        out = run_processor('feature_importance', df, label='duration', method='random_forest')
        self.assertTrue(len(out) > 0)
        self.assertTrue(out['importance'].notna().all())

    def test_feature_importance_iv_requires_binary_label(self):
        df = pd.DataFrame({
            'x': [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            'y': [0, 1, 2, 0, 1, 2],
        })
        with self.assertRaises(ValueError) as ctx:
            run_processor('feature_importance', df, label='y', metrics='iv')
        self.assertIn('二分类', str(ctx.exception))

    def test_feature_importance_requires_label(self):
        df = pd.DataFrame({'x': [1.0, 2.0], 'y': [0, 1]})
        with self.assertRaises(ValueError):
            run_processor('feature_importance', df)
        with self.assertRaises(ValueError):
            run_processor('feature_importance', df, label='nope')


if __name__ == '__main__':
    unittest.main()
