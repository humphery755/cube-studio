import os
import shutil
import tempfile
import unittest

import pandas as pd

import launcher
from processors import REGISTRY
from test_launcher import _args


def run_processor(_process, df, dfs=None, **kwargs):
    args = _args(**kwargs)
    return REGISTRY[_process](args, dfs if dfs is not None else [df])


class UnionJoinTest(unittest.TestCase):
    def test_union_join_data_union_concat(self):
        left = pd.DataFrame({'a': [1, 2]})
        right = pd.DataFrame({'a': [3]})
        out = run_processor('union_join_data', left, dfs=[left, right], mode='union')['output.csv']
        self.assertEqual(list(out['a']), [1, 2, 3])

    def test_union_join_data_join_on_requires_on(self):
        left = pd.DataFrame({'k': [1], 'a': ['x']})
        with self.assertRaises(ValueError):
            run_processor('union_join_data', left, dfs=[left, left], mode='join')

    def test_union_join_data_join_merges(self):
        left = pd.DataFrame({'k': [1, 2], 'a': ['x', 'y']})
        right = pd.DataFrame({'k': [2, 3], 'b': ['p', 'q']})
        out = run_processor('union_join_data', left, dfs=[left, right], mode='join', on='k', how='inner')['output.csv']
        self.assertEqual(list(out['k']), [2])
        self.assertEqual(list(out['b']), ['p'])


class RunSqlTest(unittest.TestCase):
    def test_run_sql_select_from_t1(self):
        df = pd.DataFrame({'a': [1, 2, 3], 'b': [10, 20, 30]})
        out = run_processor('run_sql', df, sql='SELECT sum(a) AS s FROM t1')['output.csv']
        self.assertEqual(list(out['s']), [6])

    def test_run_sql_bad_sql_raises(self):
        df = pd.DataFrame({'a': [1]})
        with self.assertRaises(ValueError):
            run_processor('run_sql', df, sql='SELECT * FROM nope_table')
        with self.assertRaises(ValueError):
            run_processor('run_sql', df, sql=None)


class SortIndexTest(unittest.TestCase):
    def test_sort_by_and_ascending(self):
        df = pd.DataFrame({'a': [3, 1, 2], 'b': ['c', 'a', 'b']})
        out = run_processor('sort', df, by='a', ascending=True)['output.csv']
        self.assertEqual(list(out['a']), [1, 2, 3])
        desc = run_processor('sort', df, by='a', ascending=False)['output.csv']
        self.assertEqual(list(desc['a']), [3, 2, 1])
        with self.assertRaises(ValueError):
            run_processor('sort', df, by='nope')

    def test_index_process_three_operations(self):
        df = pd.DataFrame({'a': [1, 2]}, index=[5, 6])
        added = run_processor('index_process', df, operation='add_index', name='seq')['output.csv']
        self.assertEqual(list(added['a']), [1, 2])
        to_column = run_processor('index_process', df, operation='index_to_column', name='row_id')['output.csv']
        self.assertIn('row_id', to_column.columns)
        renamed = run_processor('index_process', df, operation='rename_index', name='row_id')['output.csv']
        self.assertEqual(renamed.index.name, 'row_id')
        with self.assertRaises(ValueError):
            run_processor('index_process', df, operation='nope')


class DataSplitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='data_process_reshape_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_data_split_row_split_writes_train_test(self):
        df = pd.DataFrame({'a': list(range(10)), 'y': [0, 1] * 5})
        outputs = run_processor('data_split', df, method='row_split', test_size=0.2, random_state=42)
        self.assertEqual(sorted(outputs), ['test.csv', 'train.csv'])
        self.assertEqual(len(outputs['test.csv']), 2)
        self.assertEqual(len(outputs['train.csv']), 8)
        # launcher 把多结果写到目录
        out_dir = os.path.join(self.tmp, 'split_out')
        code = launcher.main([
            '--process_type', 'data_split', '--method', 'row_split', '--test_size', '0.2',
            '--input', write_csv(df, self.tmp), '--output', out_dir,
        ])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(out_dir, 'train.csv')))
        self.assertTrue(os.path.exists(os.path.join(out_dir, 'test.csv')))

    def test_data_split_column_split_delimiter(self):
        df = pd.DataFrame({'a': ['1,2', '3,4'], 'b': [9, 9]})
        out = run_processor('data_split', df, method='column_split', columns='a', delimiter=',')['output.csv']
        self.assertIn('a_1', out.columns)
        self.assertIn('a_2', out.columns)
        self.assertEqual(list(out['a_1']), ['1', '3'])

    def test_data_split_column_select(self):
        df = pd.DataFrame({'a': [1], 'b': [2], 'c': [3]})
        out = run_processor('data_split', df, method='column_select', columns='a,c')['output.csv']
        self.assertEqual(list(out.columns), ['a', 'c'])

    def test_data_split_svd_components(self):
        df = pd.DataFrame({'a': [1.0, 2.0, 3.0], 'b': [2.0, 4.1, 5.9], 'c': [5.0, 1.0, 3.0]})
        out = run_processor('data_split', df, method='svd', n_components=2)['output.csv']
        self.assertEqual(list(out.columns), ['SVD1', 'SVD2'])


class SampleTest(unittest.TestCase):
    def setUp(self):
        self.df = pd.DataFrame({'a': list(range(100)), 'y': [0] * 80 + [1] * 20})

    def test_sample_random_n(self):
        out = run_processor('sample', self.df, method='random', n=10, random_state=42)['output.csv']
        self.assertEqual(len(out), 10)

    def test_sample_stratified_keeps_ratio(self):
        out = run_processor('sample', self.df, method='stratified', n=50, label='y', random_state=42)['output.csv']
        self.assertEqual(len(out), 50)
        self.assertEqual(int((out['y'] == 1).sum()), 10)  # 20% 的少数类比例保持

    def test_sample_oversample_balances(self):
        out = run_processor('sample', self.df, method='oversample', label='y', random_state=42)['output.csv']
        self.assertEqual(int((out['y'] == 1).sum()), 80)  # 少数类补齐到多数类

    def test_sample_undersample_reduces_majority(self):
        out = run_processor('sample', self.df, method='undersample', label='y', random_state=42)['output.csv']
        self.assertEqual(int((out['y'] == 0).sum()), 20)
        self.assertEqual(int((out['y'] == 1).sum()), 20)

    def test_sample_requires_size_and_label(self):
        with self.assertRaises(ValueError):
            run_processor('sample', self.df, method='random')
        with self.assertRaises(ValueError):
            run_processor('sample', self.df, method='stratified', n=10)


def write_csv(df, tmp):
    path = os.path.join(tmp, 'in.csv')
    df.to_csv(path, index=False)
    return path


if __name__ == '__main__':
    unittest.main()
