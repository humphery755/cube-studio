"""算子冒烟测试：行/列/特征/机器学习算子用本机 pandas/scikit-learn 真实执行；
DuckDB 依赖的算子在本机未安装 duckdb 时 skip（安装 duckdb 后自动启用）。"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

import pandas as pd

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app')
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from ctx import Context  # noqa: E402
from operators import OPERATOR_REGISTRY  # noqa: E402

HAS_DUCKDB = importlib.util.find_spec('duckdb') is not None
HAS_PYARROW = importlib.util.find_spec('pyarrow') is not None


def _ctx(tmpdir):
    return Context(pipeline_id='1', run_id='r1', now_ts='2027-01-01 08:00:00', results_root=tmpdir)


def _call(tmpdir, key, upstream=None, **params):
    return OPERATOR_REGISTRY[key](_ctx(tmpdir), upstream or {}, **params)


SAMPLE_DF = pd.DataFrame({
    'name': ['alice', 'bob', 'carol', 'dave'],
    'amount': [100, 200, 150, 200],
    'group': ['a', 'a', 'b', 'b'],
    'tags': [['x', 'y'], ['z'], [], ['w']],
})


class RowColOpsSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _df(self):
        return SAMPLE_DF.copy()

    def test_row_ops(self):
        upstream = {'u': self._df()}
        filtered = _call(self.tmp.name, 'filter_rows', upstream, condition='amount >= 150')
        self.assertEqual(len(filtered), 3)
        sampled = _call(self.tmp.name, 'sample_rows', upstream, n='2', seed='1')
        self.assertEqual(len(sampled), 2)
        dedup = _call(self.tmp.name, 'drop_duplicates', upstream, subset='amount')
        self.assertEqual(len(dedup), 3)
        sorted_df = _call(self.tmp.name, 'sort_rows', upstream, by='amount', ascending='0')
        self.assertEqual(sorted_df.iloc[0]['amount'], 200)
        limited = _call(self.tmp.name, 'limit_rows', upstream, n='2')
        self.assertEqual(len(limited), 2)
        with_null = self._df()
        with_null.loc[0, 'amount'] = None
        dropped = _call(self.tmp.name, 'drop_null_rows', {'u': with_null}, subset='amount')
        self.assertEqual(len(dropped), 3)
        exploded = _call(self.tmp.name, 'explode_column', upstream, column='tags')
        self.assertGreaterEqual(len(exploded), 4)

    def test_col_ops(self):
        upstream = {'u': self._df()}
        selected = _call(self.tmp.name, 'select_columns', upstream, columns='name,amount')
        self.assertEqual(list(selected.columns), ['name', 'amount'])
        dropped = _call(self.tmp.name, 'drop_columns', upstream, columns='tags,group')
        self.assertEqual(list(dropped.columns), ['name', 'amount'])
        renamed = _call(self.tmp.name, 'rename_columns', upstream, mapping='{"name":"user"}')
        self.assertIn('user', renamed.columns)
        added = _call(self.tmp.name, 'add_column', upstream, name='double', expression='amount * 2')
        self.assertEqual(added.iloc[0]['double'], 200)
        casted = _call(self.tmp.name, 'cast_types', upstream, column='amount', dtype='float')
        self.assertEqual(str(casted['amount'].dtype), 'float64')
        filled_df = self._df()
        filled_df.loc[0, 'amount'] = None
        filled = _call(self.tmp.name, 'fill_missing', {'u': filled_df}, columns='amount', method='value', value='0')
        self.assertEqual(filled.iloc[0]['amount'], 0)
        mean_filled = _call(self.tmp.name, 'fill_missing', {'u': filled_df}, columns='amount', method='mean')
        self.assertFalse(mean_filled['amount'].isna().any())
        upper = _call(self.tmp.name, 'string_transform', upstream, column='name', operation='upper')
        self.assertEqual(upper.iloc[0]['name'], 'ALICE')
        replaced = _call(self.tmp.name, 'string_transform', upstream, column='name',
                         operation='replace', arg1='a', arg2='A')
        self.assertEqual(replaced.iloc[0]['name'], 'Alice')

    def test_pandas_agg_join_ops(self):
        upstream = {'u': self._df()}
        piv = _call(self.tmp.name, 'pivot_table', upstream, index='name',
                    columns='group', values='amount', aggfunc='sum')
        self.assertEqual(len(piv), 4)
        melted = _call(self.tmp.name, 'melt_table', upstream, id_vars='name',
                       value_vars='amount,group')
        self.assertIn('variable', melted.columns)
        ct = _call(self.tmp.name, 'crosstab_table', upstream, index='group', columns='name')
        self.assertEqual(len(ct), 2)

    def test_feature_ops(self):
        upstream = {'u': self._df()}
        onehot = _call(self.tmp.name, 'one_hot_encode', upstream, columns='group')
        self.assertTrue(any(col.startswith('group_') for col in onehot.columns))
        labeled = _call(self.tmp.name, 'label_encode', upstream, columns='group')
        self.assertTrue(labeled['group'].isin([0, 1]).all())
        binned = _call(self.tmp.name, 'discretize_bins', upstream, column='amount', n_bins='2',
                       strategy='uniform')
        self.assertIn('amount_bin', binned.columns)
        scaled = _call(self.tmp.name, 'standard_scale', upstream, columns='amount')
        self.assertAlmostEqual(float(scaled['amount'].mean()), 0.0, places=6)

    def test_ml_ops(self):
        upstream = {'u': self._df()}
        split = _call(self.tmp.name, 'train_test_split', upstream, test_size='0.5', random_state='1')
        self.assertEqual(split['train_rows'] + split['test_rows'], 4)
        reg_df = pd.DataFrame({'x': [1, 2, 3, 4, 5], 'y': [2, 4, 6, 8, 10]})
        reg = _call(self.tmp.name, 'linear_regression', {'u': reg_df}, target='y', features='x')
        self.assertAlmostEqual(reg['coef']['x'], 2.0, places=6)
        self.assertAlmostEqual(reg['r2'], 1.0, places=6)
        clf_df = pd.DataFrame({'x': [1, 2, 3, 4], 'label': ['a', 'a', 'b', 'b']})
        clf = _call(self.tmp.name, 'random_forest_classifier', {'u': clf_df}, target='label',
                    features='x', n_estimators='5', random_state='1')
        self.assertEqual(sorted(clf['classes']), ['a', 'b'])
        clustered = _call(self.tmp.name, 'kmeans_cluster', {'u': reg_df}, columns='x',
                          n_clusters='2', random_state='1')
        self.assertIn('cluster', clustered.columns)

    def test_control_ops(self):
        upstream = {'u': self._df()}
        matched = _call(self.tmp.name, 'branch_filter', upstream, condition='amount >= 200')
        self.assertEqual(len(matched), 2)
        unmatched = _call(self.tmp.name, 'branch_filter', upstream, condition='amount >= 200',
                          output='unmatched')
        self.assertEqual(len(unmatched), 2)
        checked = _call(self.tmp.name, 'assert_rows', upstream, min_rows='1', max_rows='10')
        self.assertEqual(len(checked), 4)
        with self.assertRaisesRegex(RuntimeError, 'assert_rows'):
            _call(self.tmp.name, 'assert_rows', upstream, min_rows='10')
        passthrough = _call(self.tmp.name, 'wait_delay', upstream, seconds='0')
        self.assertEqual(len(passthrough), 4)

    def test_result_alert_and_custom_python(self):
        result = _call(self.tmp.name, 'result_alert', message='hello ${RUN_ID}', level='warn', user='admin')
        self.assertTrue(result['alerted'])
        alerts = os.path.join(self.tmp.name, '1', 'r1', 'alerts.jsonl')
        with open(alerts, encoding='utf-8') as handle:
            record = json.loads(handle.readline())
        self.assertEqual(record['level'], 'warn')
        self.assertEqual(record['user'], 'admin')
        custom = _call(self.tmp.name, 'custom_python',
                       code='import pandas as pd\nresult = pd.DataFrame({"a": [1, 2]})')
        self.assertEqual(len(custom), 2)
        with self.assertRaisesRegex(RuntimeError, 'result'):
            _call(self.tmp.name, 'custom_python', code='x = 1')

    def test_platform_write_csv_and_json(self):
        upstream = {'u': self._df()}
        csv_path = os.path.join(self.tmp.name, 'out', 'data.csv')
        written = _call(self.tmp.name, 'platform_dataset_write', upstream, path=csv_path, format='csv')
        self.assertEqual(written['rows'], 4)
        self.assertTrue(os.path.exists(csv_path))
        json_path = os.path.join(self.tmp.name, 'out', 'data.json')
        _call(self.tmp.name, 'platform_dataset_write', upstream, path=json_path, format='json')
        self.assertTrue(os.path.exists(json_path))

    @unittest.skipUnless(HAS_PYARROW, 'pyarrow 未安装，跳过 parquet 写出冒烟')
    def test_platform_write_parquet(self):
        path = os.path.join(self.tmp.name, 'out', 'data.parquet')
        _call(self.tmp.name, 'platform_dataset_write', {'u': self._df()}, path=path, format='parquet')
        self.assertTrue(os.path.exists(path))

    def test_errors_are_explicit(self):
        with self.assertRaisesRegex(ValueError, '列不存在'):
            _call(self.tmp.name, 'select_columns', {'u': self._df()}, columns='nope')
        with self.assertRaisesRegex(ValueError, '缺少'):
            _call(self.tmp.name, 'filter_rows', {'u': self._df()}, condition='')
        with self.assertRaisesRegex(ValueError, '没有上游'):
            _call(self.tmp.name, 'limit_rows', {})


@unittest.skipUnless(HAS_DUCKDB, 'duckdb 未安装，跳过 DuckDB 引擎算子冒烟')
class DuckdbOpsSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_ingest_csv_and_platform_read(self):
        csv_path = os.path.join(self.tmp.name, 'in.csv')
        SAMPLE_DF.drop(columns=['tags']).to_csv(csv_path, index=False)
        result = _call(self.tmp.name, 'csv_read', path=csv_path)
        self.assertEqual(len(result), 4)
        platform_result = _call(self.tmp.name, 'platform_dataset_read', path=csv_path, format='csv')
        self.assertEqual(len(platform_result), 4)

    def test_group_aggregate_join_union(self):
        df = SAMPLE_DF.drop(columns=['tags'])
        agg = _call(self.tmp.name, 'group_aggregate', {'u': df},
                    group_cols='group', aggregations='amount:sum,amount:count')
        self.assertIn('amount_sum', agg.columns)
        left = pd.DataFrame({'id': [1, 2], 'name': ['a', 'b']})
        right = pd.DataFrame({'id': [1, 3], 'score': [10, 30]})
        joined = _call(self.tmp.name, 'join_tables', {'l': left, 'r': right},
                       left_col='id', right_col='id', join_type='left')
        self.assertEqual(len(joined), 2)
        self.assertIn('score', joined.columns)
        unioned = _call(self.tmp.name, 'union_tables', {'a': left, 'b': left})
        self.assertEqual(len(unioned), 4)

    def test_window_ops(self):
        df = pd.DataFrame({'grp': ['a', 'a', 'b'], 'ts': [1, 2, 1], 'val': [10, 20, 5]})
        ranked = _call(self.tmp.name, 'window_rank', {'u': df}, partition_by='grp',
                       order_by='ts', method='row_number', output_col='rn')
        self.assertEqual(list(ranked['rn']), [1, 2, 1])
        cumsum = _call(self.tmp.name, 'window_cumsum', {'u': df}, value_col='val',
                       partition_by='grp', order_by='ts', output_col='cs')
        self.assertEqual(list(cumsum['cs']), [10, 30, 5])
        lags = _call(self.tmp.name, 'window_lag_lead', {'u': df}, column='val',
                     direction='lag', offset='1', partition_by='grp', order_by='ts',
                     output_col='prev')
        self.assertTrue(pd.isna(lags['prev'].iloc[0]))
        rolling = _call(self.tmp.name, 'window_rolling_mean', {'u': df}, column='val',
                        window_size='2', partition_by='grp', order_by='ts',
                        output_col='ma')
        self.assertAlmostEqual(float(rolling['ma'].iloc[1]), 15.0)


if __name__ == '__main__':
    unittest.main()
