# -*- coding: utf-8 -*-
"""paddlespeech-train 单测：argparse 契约、数据集/工具目录解析、配置渲染与命令执行（桩 runner）。

运行：cd job-template && PYTHONPATH=job/paddlespeech-train ../.venv/bin/python -m unittest discover -s job/paddlespeech-train/tests
"""
import ast
import os
import shutil
import sys
import tempfile
import unittest

import yaml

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


class PaddlespeechTrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='paddlespeech_train_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.tools_dir = os.path.join(self.tmp, 'PaddleSpeech')
        os.makedirs(os.path.join(self.tools_dir, 'paddlespeech', 't2s', 'exps', 'fastspeech2'))
        self.train_script = os.path.join(
            self.tools_dir, 'paddlespeech', 't2s', 'exps', 'fastspeech2', 'train.py')
        open(self.train_script, 'w').close()
        self.dataset_dir = os.path.join(self.tmp, 'dataset')
        os.makedirs(os.path.join(self.dataset_dir, 'dump', 'train', 'norm'))
        os.makedirs(os.path.join(self.dataset_dir, 'dump', 'dev', 'norm'))
        for rel in ('dump/train/norm/metadata.jsonl', 'dump/dev/norm/metadata.jsonl',
                    'dump/phone_id_map.txt', 'dump/speaker_id_map.txt'):
            path = os.path.join(self.dataset_dir, rel)
            with open(path, 'w', encoding='utf-8') as f:
                f.write('{}\n')
        self.output_dir = os.path.join(self.tmp, 'out')

    def _args(self, *extra):
        return train.build_parser().parse_args(
            ['--dataset_dir', self.dataset_dir, '--tools_dir', self.tools_dir,
             '--output_dir', self.output_dir] + list(extra))

    def test_argparse_names(self):
        expected = {
            '--language', '--dataset_dir', '--pretrained_model_dir', '--tools_dir',
            '--output_dir', '--epochs', '--batch_size', '--learning_rate', '--config',
            '--ngpu', '--num_workers', '--seed', '--resume',
        }
        self.assertEqual(_ast_arg_names(train.__file__), expected)

    def test_defaults(self):
        args = train.build_parser().parse_args([])
        self.assertEqual(args.language, 'zh')
        self.assertEqual(args.tools_dir, '/opt/PaddleSpeech')
        self.assertEqual(args.epochs, 200)
        self.assertEqual(args.batch_size, 64)
        self.assertEqual(args.ngpu, 1)

    def test_validate_args(self):
        train.validate_args(self._args())
        for flag, value in (('--epochs', '0'), ('--batch_size', '0'),
                            ('--learning_rate', '0'), ('--ngpu', '-1'),
                            ('--num_workers', '-1')):
            with self.assertRaises(ValueError, msg=flag):
                train.validate_args(self._args(flag, value))

    def test_resolve_tools_dir(self):
        self.assertEqual(train.resolve_tools_dir(self.tools_dir), os.path.abspath(self.tools_dir))
        with self.assertRaises(FileNotFoundError):
            train.resolve_tools_dir(os.path.join(self.tmp, 'missing'))
        os.makedirs(os.path.join(self.tmp, 'empty_tools'))
        with self.assertRaises(FileNotFoundError):
            train.resolve_tools_dir(os.path.join(self.tmp, 'empty_tools'))

    def test_resolve_dataset_files_with_and_without_dump_prefix(self):
        files = train.resolve_dataset_files(self.dataset_dir)
        self.assertTrue(files['train_metadata'].endswith(os.path.join('dump', 'train', 'norm', 'metadata.jsonl')))
        self.assertTrue(files['speaker_dict'].endswith('speaker_id_map.txt'))

        flat = os.path.join(self.tmp, 'flat_dataset')
        os.makedirs(os.path.join(flat, 'train'))
        os.makedirs(os.path.join(flat, 'dev'))
        for rel in ('train/metadata.jsonl', 'dev/metadata.jsonl', 'phone_id_map.txt'):
            open(os.path.join(flat, rel), 'w').close()
        files_flat = train.resolve_dataset_files(flat)
        self.assertTrue(files_flat['train_metadata'].endswith(os.path.join('train', 'metadata.jsonl')))
        self.assertIsNone(files_flat['speaker_dict'])

        missing = os.path.join(self.tmp, 'bad_dataset')
        os.makedirs(missing)
        with self.assertRaises(FileNotFoundError):
            train.resolve_dataset_files(missing)
        with self.assertRaises(FileNotFoundError):
            train.resolve_dataset_files(os.path.join(self.tmp, 'no_dataset'))

    def test_render_config_overrides(self):
        args = self._args('--epochs', '5', '--batch_size', '8', '--learning_rate', '0.002',
                          '--num_workers', '3', '--seed', '7')
        text = train.render_config(args)
        cfg = yaml.safe_load(text)
        self.assertEqual(cfg['max_epoch'], 5)
        self.assertEqual(cfg['batch_size'], 8)
        self.assertEqual(cfg['num_workers'], 3)
        self.assertEqual(cfg['seed'], 7)
        self.assertEqual(cfg['optimizer']['learning_rate'], 0.002)
        self.assertEqual(cfg['model']['adim'], 384)
        self.assertEqual(cfg['n_mels'], 80)
        with self.assertRaises(FileNotFoundError):
            train.render_config(self._args('--config', os.path.join(self.tmp, 'no.yaml')))
        bad = os.path.join(self.tmp, 'bad.yaml')
        with open(bad, 'w', encoding='utf-8') as f:
            f.write('foo: 1\n')
        with self.assertRaises(ValueError):
            train.render_config(self._args('--config', bad))

    def test_prepare_checkpoints_pretrained_and_resume(self):
        pre_dir = os.path.join(self.tmp, 'pretrained')
        os.makedirs(pre_dir)
        open(os.path.join(pre_dir, 'snapshot_iter_100.pdz'), 'w').close()
        open(os.path.join(pre_dir, 'records.jsonl'), 'w').close()
        target = train.prepare_checkpoints(self._args('--pretrained_model_dir', pre_dir))
        self.assertEqual(target, os.path.join(self.output_dir, 'checkpoints'))
        self.assertTrue(os.path.exists(os.path.join(target, 'snapshot_iter_100.pdz')))
        self.assertTrue(os.path.exists(os.path.join(target, 'records.jsonl')))

        empty = os.path.join(self.tmp, 'empty_ckpt')
        os.makedirs(empty)
        with self.assertRaises(FileNotFoundError):
            train.prepare_checkpoints(self._args('--pretrained_model_dir', empty))

        resume_file = os.path.join(self.tmp, 'resume_iter_5.pdz')
        open(resume_file, 'w').close()
        out2 = os.path.join(self.tmp, 'out2')
        args2 = train.build_parser().parse_args(
            ['--output_dir', out2, '--resume', resume_file])
        target2 = train.prepare_checkpoints(args2)
        self.assertTrue(os.path.exists(os.path.join(target2, 'resume_iter_5.pdz')))
        with self.assertRaises(FileNotFoundError):
            train.prepare_checkpoints(self._args('--resume', os.path.join(self.tmp, 'nope.pdz')))
        bad_resume = os.path.join(self.tmp, 'resume.txt')
        open(bad_resume, 'w').close()
        with self.assertRaises(ValueError):
            train.prepare_checkpoints(self._args('--resume', bad_resume))
        self.assertIsNone(train.prepare_checkpoints(self._args()))

    def test_build_train_command_includes_flags(self):
        args = self._args('--ngpu', '2')
        files = train.resolve_dataset_files(self.dataset_dir)
        cmd = train.build_train_command(args, files, '/tmp/cfg.yaml', self.tools_dir)
        self.assertEqual(cmd[0], sys.executable)
        self.assertTrue(cmd[1].endswith(os.path.join('paddlespeech', 't2s', 'exps',
                                                     'fastspeech2', 'train.py')))
        self.assertIn('--config', cmd)
        self.assertIn('--train-metadata', cmd)
        self.assertIn('--dev-metadata', cmd)
        self.assertIn('--phones-dict', cmd)
        self.assertIn('--speaker-dict', cmd)
        self.assertIn('--ngpu', cmd)
        self.assertIn('2', cmd)
        self.assertEqual(cmd[cmd.index('--output-dir') + 1], os.path.abspath(self.output_dir))
        files_no_spk = dict(files, speaker_dict=None)
        self.assertNotIn('--speaker-dict',
                         train.build_train_command(args, files_no_spk, '/tmp/cfg.yaml', self.tools_dir))

    def test_run_training_with_stub_runner(self):
        captured = []

        def runner(cmd, **kwargs):
            captured.append((cmd, kwargs))

        args = self._args('--epochs', '4', '--batch_size', '16')
        cmd = train.run_training(args, runner=runner)
        self.assertEqual(captured[0][0], cmd)
        self.assertEqual(captured[0][1]['cwd'], os.path.abspath(self.tools_dir))
        self.assertTrue(captured[0][1]['check'])
        self.assertTrue(captured[0][1]['env']['PYTHONPATH'].startswith(os.path.abspath(self.tools_dir)))
        config_path = os.path.join(self.output_dir, 'run_config.yaml')
        self.assertTrue(os.path.exists(config_path))
        cfg = yaml.safe_load(open(config_path, encoding='utf-8'))
        self.assertEqual(cfg['max_epoch'], 4)
        self.assertEqual(cfg['batch_size'], 16)
        self.assertEqual(cmd[cmd.index('--config') + 1], config_path)


class PaddlespeechServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='paddlespeech_server_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_server_argparse_names(self):
        names = _ast_arg_names(server.__file__)
        self.assertTrue({'--model_dir', '--config', '--checkpoint', '--phones_dict',
                         '--speaker_dict', '--lang', '--spk_id', '--voc', '--voc_dir',
                         '--host', '--port'} <= names)

    def test_resolve_config_and_checkpoint(self):
        model_dir = os.path.join(self.tmp, 'out')
        os.makedirs(os.path.join(model_dir, 'checkpoints'))
        open(os.path.join(model_dir, 'run_config.yaml'), 'w').close()
        ckpt1 = os.path.join(model_dir, 'checkpoints', 'snapshot_iter_1.pdz')
        ckpt2 = os.path.join(model_dir, 'checkpoints', 'snapshot_iter_2.pdz')
        open(ckpt1, 'w').close()
        open(ckpt2, 'w').close()
        os.utime(ckpt1, (1, 1))
        os.utime(ckpt2, (2, 2))
        self.assertEqual(server.resolve_checkpoint(model_dir),
                         os.path.abspath(ckpt2))
        self.assertEqual(server.resolve_checkpoint(model_dir, ckpt1),
                         os.path.abspath(ckpt1))
        with self.assertRaises(FileNotFoundError):
            server.resolve_checkpoint(model_dir, os.path.join(self.tmp, 'missing.pdz'))
        self.assertEqual(server.resolve_config(model_dir),
                         os.path.join(model_dir, 'run_config.yaml'))
        with self.assertRaises(FileNotFoundError):
            server.resolve_config(os.path.join(self.tmp, 'empty_dir'))
        with self.assertRaises(FileNotFoundError):
            server.resolve_checkpoint(os.path.join(self.tmp, 'empty_dir'))

    def test_build_tts_kwargs(self):
        args = server.build_parser().parse_args(
            ['--phones_dict', '/p/phone.txt', '--speaker_dict', '/p/spk.txt',
             '--voc_dir', '/voc/pwgan', '--spk_id', '3'])
        kwargs = server.build_tts_kwargs(args, '/cfg.yaml', '/ckpt.pdz')
        self.assertEqual(kwargs['am_config'], '/cfg.yaml')
        self.assertEqual(kwargs['am_ckpt'], '/ckpt.pdz')
        self.assertEqual(kwargs['phones_dict'], '/p/phone.txt')
        self.assertEqual(kwargs['speaker_dict'], '/p/spk.txt')
        self.assertEqual(kwargs['spk_id'], 3)
        self.assertEqual(kwargs['voc_config'], os.path.join('/voc/pwgan', 'default.yaml'))
        self.assertEqual(kwargs['voc_ckpt'], os.path.join('/voc/pwgan', 'snapshot_iter_1000000.pdz'))
        self.assertEqual(kwargs['voc_stat'], os.path.join('/voc/pwgan', 'feats_stats.npy'))


if __name__ == '__main__':
    unittest.main()
