# -*- coding: utf-8 -*-
"""structbert-train 单测：argparse 契约、表格加载/标签校验、本地数据集与指标产出。

运行：cd job-template && PYTHONPATH=job/structbert-train ../.venv/bin/python -m unittest discover -s job/structbert-train/tests
"""
import ast
import json
import os
import shutil
import tempfile
import unittest

import train
import server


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


class StructbertTrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='structbert_train_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.train_csv = os.path.join(self.tmp, 'train.csv')
        self.eval_csv = os.path.join(self.tmp, 'eval.csv')
        with open(self.train_csv, 'w', encoding='utf-8') as f:
            f.write('text,label\n')
            for i in range(4):
                f.write('good text %d,pos\n' % i)
            for i in range(4):
                f.write('bad text %d,neg\n' % i)
        with open(self.eval_csv, 'w', encoding='utf-8') as f:
            f.write('text,label\ngood eval,pos\nbad eval,neg\n')

    def _args(self, *extra):
        return train.build_parser().parse_args(
            ['--train_file', self.train_csv, '--eval_file', self.eval_csv,
             '--output_dir', os.path.join(self.tmp, 'out')] + list(extra))

    def test_argparse_names(self):
        expected = {
            '--model_dir', '--train_file', '--eval_file', '--output_dir', '--text_column',
            '--label_column', '--num_labels', '--max_length', '--epochs', '--batch_size',
            '--learning_rate', '--seed', '--mode', '--delimiter',
        }
        self.assertEqual(_ast_arg_names(train.__file__), expected)

    def test_defaults(self):
        args = train.build_parser().parse_args([])
        self.assertEqual(args.model_dir, 'damo/nlp_structbert_backbone_base_std')
        self.assertEqual(args.epochs, 3)
        self.assertEqual(args.mode, 'train')
        self.assertEqual(args.delimiter, ',')

    def test_load_table_csv_tsv_jsonl_json(self):
        rows = train.load_table(self.train_csv)
        self.assertEqual(len(rows), 8)
        tsv = os.path.join(self.tmp, 'data.tsv')
        with open(tsv, 'w', encoding='utf-8') as f:
            f.write('text\tlabel\nhello\tA\n')
        rows = train.load_table(tsv, 'tab')
        self.assertEqual(rows[0]['label'], 'A')
        jsonl = os.path.join(self.tmp, 'data.jsonl')
        with open(jsonl, 'w', encoding='utf-8') as f:
            f.write('{"text":"a","label":"x"}\n{"text":"b","label":"y"}\n')
        self.assertEqual(len(train.load_table(jsonl)), 2)
        js = os.path.join(self.tmp, 'data.json')
        with open(js, 'w', encoding='utf-8') as f:
            json.dump([{'text': 'a', 'label': 'x'}], f)
        self.assertEqual(len(train.load_table(js)), 1)
        with self.assertRaises(FileNotFoundError):
            train.load_table(os.path.join(self.tmp, 'missing.csv'))
        empty = os.path.join(self.tmp, 'empty.csv')
        open(empty, 'w').close()
        with self.assertRaises(ValueError):
            train.load_table(empty)
        bad_jsonl = os.path.join(self.tmp, 'bad.jsonl')
        with open(bad_jsonl, 'w', encoding='utf-8') as f:
            f.write('[1,2,3]\n')
        with self.assertRaises(ValueError):
            train.load_table(bad_jsonl)

    def test_extract_texts_labels_errors(self):
        texts, labels = train.extract_texts_labels(
            [{'t': 'a', 'l': '1'}, {'t': 'b', 'l': '2'}], 't', 'l')
        self.assertEqual(texts, ['a', 'b'])
        self.assertEqual(labels, ['1', '2'])
        with self.assertRaises(ValueError):
            train.extract_texts_labels([{'t': 'a'}], 't', 'l')
        with self.assertRaises(ValueError):
            train.extract_texts_labels([{'t': '', 'l': 'x'}], 't', 'l')
        with self.assertRaises(ValueError):
            train.extract_texts_labels([{'t': 'a', 'l': None}], 't', 'l')

    def test_build_label_list_and_num_labels(self):
        labels = train.build_label_list(['pos', 'neg', 'pos'])
        self.assertEqual(labels, ['neg', 'pos'])
        self.assertEqual(train.build_label_list(['a', 'b'], ['b']), ['a', 'b'])
        with self.assertRaises(ValueError):
            train.build_label_list(['only-one'])
        with self.assertRaises(ValueError):
            train.build_label_list(['a', 'b'], ['a', 'c'])
        self.assertEqual(train.validate_num_labels(0, ['a', 'b']), 2)
        self.assertEqual(train.validate_num_labels(2, ['a', 'b']), 2)
        with self.assertRaises(ValueError):
            train.validate_num_labels(3, ['a', 'b'])

    def test_local_table_dataset_and_prepare_data(self):
        args = self._args()
        data = train.prepare_data(args)
        self.assertEqual(data['labels'], ['neg', 'pos'])
        self.assertEqual(data['train_size'], 8)
        self.assertEqual(data['eval_size'], 2)
        ds = data['train_dataset']
        self.assertEqual(len(ds), 8)
        self.assertEqual(ds[0], {'text': 'good text 0', 'label': 'pos'})
        ts = train.build_parser().parse_args(
            ['--train_file', self.train_csv, '--eval_file', self.eval_csv,
             '--text_column', 'sentence'])
        with self.assertRaises(ValueError):
            train.prepare_data(ts)

    def test_training_hyperparams(self):
        hp = train.training_hyperparams(self._args('--epochs', '3', '--batch_size', '4',
                                                   '--learning_rate', '1e-5'), 10)
        self.assertEqual(hp['max_epochs'], 3)
        self.assertEqual(hp['learning_rate'], 1e-5)
        self.assertEqual(hp['batch_size'], 4)
        self.assertEqual(hp['total_iters'], 6)
        self.assertEqual(hp['max_length'], 128)
        with self.assertRaises(ValueError):
            train.training_hyperparams(self._args('--epochs', '0'), 10)
        with self.assertRaises(ValueError):
            train.training_hyperparams(self._args('--batch_size', '0'), 10)

    def test_resolve_eval_model_dir_and_saved_labels(self):
        out = os.path.join(self.tmp, 'out')
        with self.assertRaises(FileNotFoundError):
            train.resolve_eval_model_dir(out)
        nested = os.path.join(out, 'output')
        os.makedirs(nested)
        open(os.path.join(nested, 'configuration.json'), 'w').close()
        self.assertEqual(train.resolve_eval_model_dir(out), nested)
        with self.assertRaises(FileNotFoundError):
            train.load_saved_labels(out)
        train.write_metrics(out, {'labels': ['neg', 'pos']})
        self.assertEqual(train.load_saved_labels(out), ['neg', 'pos'])
        bad = os.path.join(self.tmp, 'bad_out')
        os.makedirs(bad)
        train.write_metrics(bad, {'labels': []})
        with self.assertRaises(ValueError):
            train.load_saved_labels(bad)


class StructbertServerTest(unittest.TestCase):
    def test_server_argparse_and_output_format(self):
        names = _ast_arg_names(server.__file__)
        self.assertTrue({'--model_dir', '--host', '--port'} <= names)
        out = {'labels': ['pos', 'neg'], 'scores': [0.8, 0.2]}
        self.assertEqual(server.normalize_pipeline_output(out), [('pos', 0.8), ('neg', 0.2)])
        self.assertEqual(server.format_result_text(out), 'pos\t0.8000\nneg\t0.2000')
        with self.assertRaises(ValueError):
            server.normalize_pipeline_output(None)
        with self.assertRaises(ValueError):
            server.normalize_pipeline_output({'foo': 1})


if __name__ == '__main__':
    unittest.main()
