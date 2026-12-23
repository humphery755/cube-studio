import unittest

import pandas as pd

from processors import REGISTRY
from test_launcher import _args


def run_processor(name, df, dfs=None, **kwargs):
    args = _args(**kwargs)
    outputs = REGISTRY[name](args, dfs if dfs is not None else [df])
    assert list(outputs) == ['output.csv'], outputs
    return outputs['output.csv']


class DataTranformTest(unittest.TestCase):
    def test_data_tranform_dtype_and_dtype_error(self):
        df = pd.DataFrame({'a': ['1', '2'], 'b': ['x', 'y']})
        out = run_processor('data_tranform', df, method='dtype', columns='a', dtype='int')
        self.assertEqual(list(out['a']), [1, 2])
        with self.assertRaises(ValueError):
            run_processor('data_tranform', df, method='dtype', columns='b', dtype='int')
        with self.assertRaises(ValueError):
            run_processor('data_tranform', df, columns='a')  # method 必填

    def test_data_tranform_binarize_threshold(self):
        df = pd.DataFrame({'v': [1.0, 2.5, 3.0]})
        out = run_processor('data_tranform', df, method='binarize', threshold=2.0)
        self.assertEqual(list(out['v']), [0, 1, 1])

    def test_data_tranform_boxcox_requires_positive(self):
        df = pd.DataFrame({'v': [1.0, 2.0, 3.0]})
        out = run_processor('data_tranform', df, method='boxcox')
        self.assertEqual(len(out), 3)
        bad = pd.DataFrame({'v': [0.0, 1.0, 2.0]})
        with self.assertRaises(ValueError):
            run_processor('data_tranform', bad, method='boxcox')

    def test_data_tranform_function_allowlist(self):
        df = pd.DataFrame({'v': [1.0, 4.0]})
        out = run_processor('data_tranform', df, method='function', func='sqrt')
        self.assertEqual(list(out['v']), [1.0, 2.0])
        with self.assertRaises(ValueError):
            run_processor('data_tranform', df, method='function', func='os.system')

    def test_data_tranform_moving_average_window(self):
        df = pd.DataFrame({'v': [1.0, 2.0, 3.0, 4.0]})
        out = run_processor('data_tranform', df, method='ma', window=2)
        self.assertTrue(pd.isna(out['v'].iloc[0]))  # 窗口不足为空
        self.assertEqual(out['v'].iloc[1], 1.5)
        self.assertEqual(out['v'].iloc[3], 3.5)

    def test_data_tranform_polynomial_degree(self):
        df = pd.DataFrame({'a': [1.0, 2.0]})
        out = run_processor('data_tranform', df, method='polynomial', degree=2)
        self.assertIn('a', out.columns)
        self.assertIn('a^2', out.columns)
        self.assertEqual(list(out['a^2']), [1.0, 4.0])


class StandardizeDiscretizeTest(unittest.TestCase):
    def test_standardize_normalize_three_methods(self):
        df = pd.DataFrame({'v': [1.0, 2.0, 3.0], 's': ['x', 'y', 'x']})
        z = run_processor('standardize_normalize', df, method='z_score')
        self.assertAlmostEqual(float(z['v'].mean()), 0.0, places=12)
        self.assertEqual(list(z['s']), ['x', 'y', 'x'])  # 非数值列不动
        mm = run_processor('standardize_normalize', df, method='min_max')
        self.assertEqual(list(mm['v']), [0.0, 0.5, 1.0])
        ma = run_processor('standardize_normalize', df, method='max_abs')
        self.assertEqual(list(ma['v']), [1.0 / 3, 2.0 / 3, 1.0])
        with self.assertRaises(ValueError):
            run_processor('standardize_normalize', df, method='nope')

    def test_discretization_equal_width_and_freq(self):
        df = pd.DataFrame({'v': [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})
        out = run_processor('discretization', df, method='equal_width', n_bins=3)
        self.assertEqual(len(set(out['v'])), 3)  # 三段分箱
        self.assertTrue(out['v'].between(0, 2).all())  # 箱编号
        freq = run_processor('discretization', df, method='equal_freq', n_bins=3)
        self.assertEqual(len(set(freq['v'])), 3)
        cluster = run_processor('discretization', df, method='cluster', n_bins=2)
        self.assertEqual(len(set(cluster['v'])), 2)


class FeatureCombineTest(unittest.TestCase):
    def test_feature_combine_expressions(self):
        df = pd.DataFrame({'a': [1.0, 2.0], 'b': [3.0, 4.0]})
        out = run_processor('feature_combine', df, expressions='c=a*b,d=a-b')
        self.assertEqual(list(out['c']), [3.0, 8.0])
        self.assertEqual(list(out['d']), [-2.0, -2.0])

    def test_feature_combine_bad_expression_raises(self):
        df = pd.DataFrame({'a': [1.0]})
        with self.assertRaises(ValueError):
            run_processor('feature_combine', df, expressions='c=a*')
        with self.assertRaises(ValueError):
            run_processor('feature_combine', df, expressions=None)


class ReductionTest(unittest.TestCase):
    def test_pca_components_and_whiten(self):
        df = pd.DataFrame({'a': [1.0, 2.0, 3.0, 4.0], 'b': [1.1, 2.2, 2.9, 4.2], 'c': [9.0, 1.0, 5.0, 3.0]})
        out = run_processor('pca', df, n_components=2)
        self.assertEqual(list(out.columns), ['PC1', 'PC2'])
        whiten = run_processor('pca', df, n_components=2, whiten=True)
        self.assertEqual(list(whiten.columns), ['PC1', 'PC2'])

    def test_dimension_reduction_pca_excludes_label(self):
        # pca 方法与 chi2 一致：特征集排除标签列（防目标泄漏）
        df = pd.DataFrame({'a': [1.0, 2.0, 3.0, 4.0], 'b': [1.1, 2.2, 2.9, 4.2],
                           'noise': [9.0, 1.0, 5.0, 3.0], 'y': [0, 1, 0, 1]})
        out = run_processor('dimension_reduction', df, method='pca', label='y')
        expected = run_processor('pca', df.drop(columns=['y']))
        pd.testing.assert_frame_equal(
            out.reset_index(drop=True), expected.reset_index(drop=True), check_dtype=False)

    def test_dimension_reduction_chi2_requires_label_and_non_negative(self):
        df = pd.DataFrame({'a': [1.0, 2.0, 3.0, 4.0], 'b': [-1.0, 0.0, 1.0, 2.0], 'y': [0, 1, 0, 1]})
        with self.assertRaises(ValueError):
            run_processor('dimension_reduction', df, method='chi2')  # 缺 label
        with self.assertRaises(ValueError):
            run_processor('dimension_reduction', df, method='chi2', label='y')  # 含负值
        ok = pd.DataFrame({'a': [1.0, 1.0, 9.0, 9.0], 'b': [1.0, 2.0, 1.0, 2.0], 'y': [0, 0, 1, 1]})
        out = run_processor('dimension_reduction', ok, method='chi2', label='y', n_components=1)
        self.assertEqual(list(out.columns), ['a'])  # 可分特征被选中


class HadamardTest(unittest.TestCase):
    def test_hadamard_multiply_two_inputs_aligned(self):
        left = pd.DataFrame({'a': [1.0, 2.0], 'b': [3.0, 4.0]})
        right = pd.DataFrame({'x': [5.0, 6.0], 'y': [7.0, 8.0]})
        out = run_processor('hadamard_multiply', left, dfs=[left, right])
        self.assertEqual(list(out['a']), [5.0, 12.0])
        self.assertEqual(list(out['b']), [21.0, 32.0])

    def test_hadamard_multiply_requires_two_inputs(self):
        df = pd.DataFrame({'a': [1.0]})
        with self.assertRaises(ValueError):
            run_processor('hadamard_multiply', df, dfs=[df])

    def test_hadamard_multiply_shape_mismatch_raises(self):
        left = pd.DataFrame({'a': [1.0, 2.0]})
        right = pd.DataFrame({'x': [1.0, 2.0, 3.0]})
        with self.assertRaises(ValueError):
            run_processor('hadamard_multiply', left, dfs=[left, right])


class DataTranformDctTest(unittest.TestCase):
    def test_data_tranform_dct_forward_roundtrip_and_types(self):
        from scipy.fft import dct
        df = pd.DataFrame({'v': [1.0, 2.0, 3.0, 4.0]})
        out = run_processor('data_tranform', df, method='dct', columns='v')
        expected = dct(df['v'], type=2, norm='ortho')
        self.assertAlmostEqual(list(out['v'])[0], expected[0])
        # 正逆 roundtrip 还原
        back = run_processor('data_tranform', out, method='dct', columns='v', inverse=True)
        for got, want in zip(back['v'], df['v']):
            self.assertAlmostEqual(got, want)
        # type 1-4 均可执行
        for t in (1, 2, 3, 4):
            run_processor('data_tranform', df, method='dct', columns='v', dct_type=t)

    def test_data_tranform_dct_rejects_non_numeric(self):
        df = pd.DataFrame({'s': ['x', 'y']})
        with self.assertRaises(ValueError):
            run_processor('data_tranform', df, method='dct', columns='s')


if __name__ == '__main__':
    unittest.main()
