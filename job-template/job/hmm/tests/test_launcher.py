# -*- coding: utf-8 -*-
"""hmm launcher 契约与分发测试（纯 Python unittest，不依赖 hmmlearn）"""
import ast
import json
import os
import unittest
from types import SimpleNamespace

import pandas as pd

import launcher
from algorithms import AlgorithmSpec

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
PATCH = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f2b.json')
TEMPLATE_KEY = 'hmm'


def _ast_args(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument':
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str) and node.args[0].value.startswith('--'):
                names.add(node.args[0].value)
    return names


class SeedContractTest(unittest.TestCase):
    def test_argparse_matches_patch_args(self):
        patch = json.load(open(PATCH, encoding='utf-8'))
        patch_args = set()
        for group in patch[TEMPLATE_KEY]['job_template_args'].values():
            patch_args.update(group)
        declared = _ast_args(os.path.join(os.path.dirname(__file__), '..', 'launcher.py'))
        self.assertEqual(declared, patch_args)

    def test_algorithm_choices_registered(self):
        patch = json.load(open(PATCH, encoding='utf-8'))
        choices = patch[TEMPLATE_KEY]['job_template_args']['参数']['--algorithm']['choice']
        for name in choices:
            self.assertIn(name, launcher.ALGORITHMS)


class DispatchTest(unittest.TestCase):
    def _args(self, **overrides):
        values = {'algorithm': 'fake', 'mode': 'train'}
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_dispatch_routes_each_mode(self):
        calls = []
        spec = AlgorithmSpec(
            train=lambda args: calls.append('train'),
            predict=lambda args: calls.append('predict'),
            evaluate=lambda args: calls.append('evaluate'),
        )
        registry = {'fake': spec}
        for mode in ('train', 'predict', 'evaluate'):
            launcher.dispatch(self._args(mode=mode), registry=registry)
        self.assertEqual(calls, ['train', 'predict', 'evaluate'])

    def test_unsupported_mode_raises(self):
        spec = AlgorithmSpec(train=lambda args: None, predict=None, evaluate=None)
        with self.assertRaisesRegex(ValueError, '不支持'):
            launcher.dispatch(self._args(mode='evaluate'), registry={'fake': spec})

    def test_unknown_algorithm_raises(self):
        with self.assertRaisesRegex(ValueError, '未知算法'):
            launcher.dispatch(self._args(algorithm='nobody'), registry={})

    def test_invalid_mode_raises(self):
        spec = AlgorithmSpec(train=lambda args: None, predict=None, evaluate=None)
        with self.assertRaisesRegex(ValueError, '不支持的 --mode'):
            launcher.dispatch(self._args(mode='search'), registry={'fake': spec})

    def test_main_returns_nonzero_on_failure(self):
        self.assertEqual(launcher.main(['--algorithm', 'nope']), 1)

    def test_parser_defaults(self):
        args = launcher.build_parser().parse_args([])
        self.assertEqual(args.algorithm, 'gaussian')
        self.assertEqual(args.n_components, 3)


class SequenceLayoutTest(unittest.TestCase):
    def test_lengths_in_first_appearance_order(self):
        from algorithms.hmm import _sequence_layout
        df = pd.DataFrame({'seq': ['a', 'b', 'a', 'a', 'b'], 'v': [1, 2, 3, 4, 5]})
        ordered, lengths = _sequence_layout(df, 'seq')
        self.assertEqual(ordered, [0, 2, 3, 1, 4])
        self.assertEqual(lengths, [3, 2])

    def test_empty_group_col_returns_single_sequence(self):
        from algorithms.hmm import _sequence_layout
        df = pd.DataFrame({'v': [1, 2]})
        ordered, lengths = _sequence_layout(df, '')
        self.assertEqual(ordered, [0, 1])
        self.assertIsNone(lengths)


if __name__ == '__main__':
    unittest.main()
