# -*- coding: utf-8 -*-
"""paddleocr-train 单测：argparse 契约、数据集/配置解析、-o 覆盖项与执行命令（桩 runner）。

运行：cd job-template && PYTHONPATH=job/paddleocr-train ../.venv/bin/python -m unittest discover -s job/paddleocr-train/tests
"""
import ast
import os
import shutil
import sys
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


class PaddleocrTrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='paddleocr_train_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.paddleocr_dir = os.path.join(self.tmp, 'PaddleOCR')
        os.makedirs(os.path.join(self.paddleocr_dir, 'tools'))
        for name in ('train.py', 'eval.py'):
            open(os.path.join(self.paddleocr_dir, 'tools', name), 'w').close()
        for task in ('rec', 'det'):
            cfg_dir = os.path.join(self.paddleocr_dir, 'configs', task, 'PP-OCRv5')
            os.makedirs(cfg_dir)
            for size in ('mobile', 'server'):
                open(os.path.join(cfg_dir, 'PP-OCRv5_%s_%s.yml' % (size, task)), 'w').close()
        self.dataset_dir = os.path.join(self.tmp, 'dataset')
        os.makedirs(self.dataset_dir)
        for name in ('train.txt', 'val.txt'):
            with open(os.path.join(self.dataset_dir, name), 'w', encoding='utf-8') as f:
                f.write('img.jpg\ttext\n')

    def _args(self, *extra):
        return train.build_parser().parse_args(
            ['--dataset_dir', self.dataset_dir, '--output_dir', os.path.join(self.tmp, 'out'),
             '--paddleocr_dir', self.paddleocr_dir] + list(extra))

    def test_argparse_names(self):
        expected = {
            '--task', '--dataset_dir', '--pretrained_model', '--output_dir',
            '--train_label_file', '--val_label_file', '--model_size', '--config',
            '--epochs', '--batch_size', '--learning_rate', '--img_height', '--img_width',
            '--num_workers', '--resume', '--mode', '--paddleocr_dir',
        }
        self.assertEqual(_ast_arg_names(train.__file__), expected)

    def test_defaults(self):
        args = train.build_parser().parse_args([])
        self.assertEqual(args.task, 'rec')
        self.assertEqual(args.model_size, 'mobile')
        self.assertEqual(args.epochs, 100)
        self.assertEqual(args.mode, 'train')

    def test_resolve_label_file_and_validate_dataset(self):
        paths = train.validate_dataset(self._args())
        self.assertTrue(paths['train_label'].endswith('train.txt'))
        self.assertTrue(paths['val_label'].endswith('val.txt'))
        self.assertEqual(paths['train_dir'], os.path.abspath(self.dataset_dir))
        with self.assertRaises(FileNotFoundError):
            train.validate_dataset(train.build_parser().parse_args(
                ['--dataset_dir', self.dataset_dir, '--train_label_file', 'missing.txt']))
        with self.assertRaises(FileNotFoundError):
            train.validate_dataset(train.build_parser().parse_args(
                ['--dataset_dir', os.path.join(self.tmp, 'nope')]))
        abs_label = os.path.join(self.tmp, 'abs_train.txt')
        open(abs_label, 'w').close()
        self.assertEqual(train.resolve_label_file(self.dataset_dir, abs_label, 'x'), abs_label)
        with self.assertRaises(ValueError):
            train.resolve_label_file(self.dataset_dir, '', 'x')

    def test_resolve_base_config(self):
        args = self._args('--task', 'det', '--model_size', 'server')
        cfg = train.resolve_base_config(args)
        self.assertTrue(cfg.endswith(os.path.join('det', 'PP-OCRv5', 'PP-OCRv5_server_det.yml')))
        custom = os.path.join(self.tmp, 'custom.yml')
        open(custom, 'w').close()
        self.assertEqual(train.resolve_base_config(self._args('--config', custom)), custom)
        with self.assertRaises(FileNotFoundError):
            train.resolve_base_config(self._args('--config', os.path.join(self.tmp, 'no.yml')))
        with self.assertRaises(FileNotFoundError):
            train.resolve_base_config(self._args('--paddleocr_dir', os.path.join(self.tmp, 'empty')))

    def test_build_override_options(self):
        args = self._args('--task', 'rec', '--epochs', '20', '--batch_size', '4',
                          '--learning_rate', '0.002', '--img_height', '32', '--img_width', '640',
                          '--num_workers', '2', '--pretrained_model', '/models/rec',
                          '--resume', '/ckpt/latest')
        paths = train.validate_dataset(args)
        options = train.build_override_options(args, paths)
        joined = '\n'.join(options)
        self.assertIn('Global.epoch_num=20', options)
        self.assertIn('Global.save_model_dir=%s' % os.path.abspath(args.output_dir), options)
        self.assertIn('Global.d2s_train_image_shape=[3,32,640]', options)
        self.assertIn('Optimizer.lr.learning_rate=0.002', options)
        self.assertIn('Train.dataset.data_dir=%s' % paths['train_dir'], options)
        self.assertIn('Train.dataset.label_file_list=[%s]' % paths['train_label'], options)
        self.assertIn('Train.loader.batch_size_per_card=4', options)
        self.assertIn('Train.loader.num_workers=2', options)
        self.assertIn('Eval.dataset.label_file_list=[%s]' % paths['val_label'], options)
        self.assertIn('Global.pretrained_model=/models/rec', options)
        self.assertIn('Global.checkpoints=/ckpt/latest', options)
        # eval 模式必须给 pretrained_model
        eval_args = self._args('--mode', 'eval')
        with self.assertRaises(ValueError):
            train.build_override_options(eval_args, train.validate_dataset(eval_args))

    def test_run_train_and_eval_commands_with_stub_runner(self):
        captured = []

        def runner(cmd, **kwargs):
            captured.append((cmd, kwargs))

        args = self._args('--task', 'rec', '--epochs', '3')
        cmd = train.run_paddleocr(args, runner=runner)
        self.assertEqual(captured[0][0], cmd)
        self.assertEqual(cmd[0], sys.executable)
        self.assertTrue(cmd[1].endswith(os.path.join('tools', 'train.py')))
        self.assertEqual(cmd[2:4], ['-c', train.resolve_base_config(args)])
        self.assertEqual(cmd[4], '-o')
        self.assertIn('Global.epoch_num=3', cmd)
        self.assertEqual(captured[0][1]['cwd'], self.paddleocr_dir)
        self.assertTrue(captured[0][1]['check'])
        self.assertTrue(os.path.isdir(args.output_dir))

        eval_args = self._args('--mode', 'eval', '--pretrained_model', '/models/rec')
        cmd_eval = train.run_paddleocr(eval_args, runner=runner)
        self.assertTrue(cmd_eval[1].endswith(os.path.join('tools', 'eval.py')))
        self.assertIn('Global.pretrained_model=/models/rec', cmd_eval)

    def test_main_returns_zero(self):
        captured = []
        rc = train.main(
            ['--dataset_dir', self.dataset_dir, '--output_dir', os.path.join(self.tmp, 'out2'),
             '--paddleocr_dir', self.paddleocr_dir],
            runner=lambda cmd, **kw: captured.append(cmd))
        self.assertEqual(rc, 0)
        self.assertEqual(len(captured), 1)


if __name__ == '__main__':
    unittest.main()
