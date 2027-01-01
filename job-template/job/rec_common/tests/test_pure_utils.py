"""rec_common 纯标准库工具测试（不依赖 torch / pandas）。"""
import os
import sys
import unittest

_JOB_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _JOB_ROOT not in sys.path:
    sys.path.insert(0, _JOB_ROOT)

from rec_common.args_utils import parse_history, parse_int_list, parse_str_list, split_evenly_ref
from rec_common.dataset_utils import split_train_test, split_train_val_test
from rec_common.sample_utils import sample_negatives


class ArgsUtilsTest(unittest.TestCase):
    def test_parse_int_list(self):
        self.assertEqual(parse_int_list('128, 64', '--hidden_dims'), [128, 64])
        for bad in ('', '128,abc', '0,64', '-1', '1,,2'):
            with self.assertRaises(ValueError):
                parse_int_list(bad, '--hidden_dims')

    def test_parse_str_list(self):
        self.assertEqual(parse_str_list('a, b,,c'), ['a', 'b', 'c'])
        self.assertEqual(parse_str_list(''), [])
        self.assertEqual(parse_str_list(None), [])

    def test_parse_history_formats(self):
        self.assertEqual(parse_history('[1, 2, 3]'), ['1', '2', '3'])
        self.assertEqual(parse_history('i1|i2'), ['i1', 'i2'])
        self.assertEqual(parse_history('1,2'), ['1', '2'])
        self.assertEqual(parse_history('[1, "a", 2]'), ['1', 'a', '2'])
        self.assertEqual(parse_history(''), [])
        self.assertEqual(parse_history(None), [])
        self.assertEqual(parse_history(['a', 1]), ['a', '1'])
        for bad in ('[1, {"x": 1}]', '[null]', '[true]', '[1.5]', '[1, 2'):
            with self.assertRaises(ValueError):
                parse_history(bad)

    def test_split_evenly_ref(self):
        self.assertEqual(split_evenly_ref(['a', 'b', 'c'], 2), [['a', 'b'], ['c']])
        with self.assertRaises(ValueError):
            split_evenly_ref(['a'], 2)


class SampleAndSplitTest(unittest.TestCase):
    def test_sample_negatives_excludes_positive_and_deterministic(self):
        rows = sample_negatives([1, 3, 2], 6, 3, seed=2022)
        self.assertEqual(len(rows), 3)
        for pos, negs in zip([1, 3, 2], rows):
            self.assertEqual(len(negs), 3)
            self.assertNotIn(pos, negs)
            self.assertTrue(all(1 <= n <= 5 for n in negs))
        self.assertEqual(rows, sample_negatives([1, 3, 2], 6, 3, seed=2022))

    def test_sample_negatives_errors(self):
        with self.assertRaises(ValueError):
            sample_negatives([1], 1, 1, 1)
        with self.assertRaises(ValueError):
            sample_negatives([0], 5, 1, 1)
        with self.assertRaises(ValueError):
            sample_negatives([1], 5, 0, 1)

    def test_split_train_val_test(self):
        train_idx, val_idx, test_idx = split_train_val_test(10, 0.2, seed=1)
        self.assertEqual(len(test_idx), 2)
        self.assertGreaterEqual(len(val_idx), 1)
        self.assertTrue(set(train_idx).isdisjoint(val_idx))
        self.assertTrue(set(train_idx + val_idx).isdisjoint(test_idx))
        self.assertEqual(len(train_idx) + len(val_idx) + len(test_idx), 10)
        with self.assertRaises(ValueError):
            split_train_val_test(10, 0, 1)
        with self.assertRaises(ValueError):
            split_train_val_test(3, 0.99, 1)

    def test_split_train_test(self):
        train_idx, test_idx = split_train_test(8, 0.25, seed=1)
        self.assertEqual(len(test_idx), 2)
        self.assertEqual(len(train_idx), 6)
        with self.assertRaises(ValueError):
            split_train_test(2, 1.0, 1)


if __name__ == '__main__':
    unittest.main()
