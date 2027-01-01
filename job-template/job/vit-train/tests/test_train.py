# -*- coding: utf-8 -*-
"""vit-train 单测：argparse 契约、数据集扫描/划分、类别数校验与指标输出。

运行：cd job-template && PYTHONPATH=job/vit-train ../.venv/bin/python -m unittest discover -s job/vit-train/tests
"""
import ast
import json
import os
import shutil
import tempfile
import unittest

import train


def _ast_arg_names(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) \
                    and first.value.startswith('--'):
                names.add(first.value)
    return names


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').close()


class VitTrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='vit_train_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _make_imagefolder(self, root, labels, per_class=5, prefix='img'):
        for label in labels:
            for i in range(per_class):
                _touch(os.path.join(root, label, '%s_%d.jpg' % (prefix, i)))

    def test_argparse_names(self):
        expected = {
            '--model_dir', '--dataset_dir', '--output_dir', '--train_split', '--eval_split',
            '--num_classes', '--epochs', '--batch_size', '--learning_rate', '--img_size',
            '--num_workers', '--seed', '--mode',
        }
        self.assertEqual(_ast_arg_names(train.__file__), expected)

    def test_defaults(self):
        args = train.build_parser().parse_args([])
        self.assertEqual(args.model_dir, 'google/vit-base-patch16-224')
        self.assertEqual(args.train_split, 0.8)
        self.assertEqual(args.eval_split, 0.2)
        self.assertEqual(args.num_classes, 0)
        self.assertEqual(args.mode, 'train')

    def test_scan_imagefolder_skips_hidden_and_non_images(self):
        root = os.path.join(self.tmp, 'ds')
        self._make_imagefolder(root, ['cat', 'dog'], per_class=2)
        _touch(os.path.join(root, '.hidden', 'x.jpg'))
        _touch(os.path.join(root, 'cat', '.hidden.jpg'))
        _touch(os.path.join(root, 'cat', 'notes.txt'))
        samples, classes = train._list_class_dir(root)
        self.assertEqual(classes, ['cat', 'dog'])
        self.assertEqual(len(samples), 4)
        empty = os.path.join(self.tmp, 'empty')
        os.makedirs(empty)
        with self.assertRaises(ValueError):
            train._list_class_dir(empty)
        with self.assertRaises(FileNotFoundError):
            train._list_class_dir(os.path.join(self.tmp, 'missing'))

    def test_split_samples_deterministic_and_ratio_counts(self):
        root = os.path.join(self.tmp, 'ds')
        self._make_imagefolder(root, ['cat', 'dog'], per_class=5)
        samples, classes = train._list_class_dir(root)
        train_a, eval_a = train.split_samples(samples, classes, 0.8, 0.2, 42)
        train_b, eval_b = train.split_samples(samples, classes, 0.8, 0.2, 42)
        self.assertEqual(train_a, train_b)
        self.assertEqual(eval_a, eval_b)
        self.assertEqual(len(train_a), 8)
        self.assertEqual(len(eval_a), 2)
        labels = {label for _p, label in samples}
        self.assertEqual(labels, {'cat', 'dog'})
        # 类别映射按字典序：cat=0, dog=1
        for path, label in train_a + eval_a:
            expected = 0 if os.path.basename(os.path.dirname(path)) == 'cat' else 1
            self.assertEqual(label, expected)

    def test_split_validation_errors(self):
        with self.assertRaises(ValueError):
            train.validate_split_ratios(0, 0.2)
        with self.assertRaises(ValueError):
            train.validate_split_ratios(0.8, 1.2)
        with self.assertRaises(ValueError):
            train.validate_split_ratios(0.9, 0.2)
        samples = [('/a.jpg', 'cat'), ('/b.jpg', 'cat')]
        with self.assertRaises(ValueError):
            train.split_samples(samples, ['cat'], 0.1, 0.2, 42)
        with self.assertRaises(ValueError):
            train.split_samples([], ['cat'], 0.8, 0.2, 42)

    def test_load_dataset_splits_prefers_train_val_subdirs(self):
        root = os.path.join(self.tmp, 'ds2')
        self._make_imagefolder(os.path.join(root, 'train'), ['cat', 'dog'], per_class=2)
        self._make_imagefolder(os.path.join(root, 'val'), ['cat'], per_class=1)
        train_items, eval_items, classes = train.load_dataset_splits(root, 0.5, 0.5, 1)
        self.assertEqual(classes, ['cat', 'dog'])
        self.assertEqual(len(train_items), 4)
        self.assertEqual(len(eval_items), 1)
        self.assertTrue(all(label == 0 for _p, label in eval_items))

    def test_resolve_class_count(self):
        self.assertEqual(train.resolve_class_count(0, ['cat', 'dog']), 2)
        self.assertEqual(train.resolve_class_count(2, ['cat', 'dog']), 2)
        with self.assertRaises(ValueError):
            train.resolve_class_count(3, ['cat', 'dog'])

    def test_validate_eval_source_and_write_metrics(self):
        out = os.path.join(self.tmp, 'out')
        with self.assertRaises(FileNotFoundError):
            train.validate_eval_source(out)
        os.makedirs(out)
        _touch(os.path.join(out, 'config.json'))
        self.assertEqual(train.validate_eval_source(out), out)
        path = train.write_metrics(out, {'accuracy': 0.9})
        self.assertEqual(path, os.path.join(out, 'metrics.json'))
        with open(path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['accuracy'], 0.9)


if __name__ == '__main__':
    unittest.main()
