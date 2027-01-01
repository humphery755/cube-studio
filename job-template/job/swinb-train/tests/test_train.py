# -*- coding: utf-8 -*-
"""swinb-train 单测：argparse 契约、配置渲染（语法可编译）、权重/检查点解析与命令构造。

运行：cd job-template && PYTHONPATH=job/swinb-train ../.venv/bin/python -m unittest discover -s job/swinb-train/tests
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


class SwinbTrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='swinb_train_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.tools_dir = os.path.join(self.tmp, 'mmdet')
        os.makedirs(os.path.join(self.tools_dir, 'tools'))
        for name in ('train.py', 'test.py'):
            open(os.path.join(self.tools_dir, 'tools', name), 'w').close()
        self.ann_dir = os.path.join(self.tmp, 'ann')
        self.img_train = os.path.join(self.tmp, 'img', 'train')
        self.img_val = os.path.join(self.tmp, 'img', 'val')
        os.makedirs(self.ann_dir)
        os.makedirs(self.img_train)
        os.makedirs(self.img_val)
        self.train_ann = os.path.join(self.ann_dir, 'train.json')
        self.eval_ann = os.path.join(self.ann_dir, 'val.json')
        for path in (self.train_ann, self.eval_ann):
            with open(path, 'w', encoding='utf-8') as f:
                f.write('{}')
        self.output_dir = os.path.join(self.tmp, 'out')

    def _argv(self, *extra):
        return [
            '--tools_dir', self.tools_dir, '--train_ann_file', self.train_ann,
            '--eval_ann_file', self.eval_ann, '--train_img_prefix', self.img_train,
            '--eval_img_prefix', self.img_val, '--output_dir', self.output_dir,
        ] + list(extra)

    def _args(self, *extra):
        return train.build_parser().parse_args(self._argv(*extra))

    def test_argparse_names(self):
        expected = {
            '--model_dir', '--output_dir', '--train_ann_file', '--eval_ann_file',
            '--train_img_prefix', '--eval_img_prefix', '--num_classes', '--epochs',
            '--batch_size', '--learning_rate', '--workers', '--img_scale',
            '--mode', '--tools_dir', '--config', '--checkpoint',
        }
        self.assertEqual(_ast_arg_names(train.__file__), expected)

    def test_defaults(self):
        args = train.build_parser().parse_args([])
        self.assertEqual(args.num_classes, 80)
        self.assertEqual(args.epochs, 12)
        self.assertEqual(args.mode, 'train')
        self.assertEqual(args.tools_dir, '/opt/mmdetection')

    def test_parse_img_scale(self):
        self.assertEqual(train.parse_img_scale('1333,800'), (1333, 800))
        self.assertEqual(train.parse_img_scale('640，640'), (640, 640))
        for bad in ('', '640', '640,abc', '0,640', '1,2,3'):
            with self.assertRaises(ValueError, msg=bad):
                train.parse_img_scale(bad)

    def test_compute_milestones(self):
        self.assertEqual(train.compute_milestones(12), [8, 11])
        self.assertEqual(train.compute_milestones(1), [1])
        self.assertTrue(all(m <= 3 for m in train.compute_milestones(3)))
        with self.assertRaises(ValueError):
            train.compute_milestones(0)

    def test_resolve_pretrained_checkpoint(self):
        self.assertEqual(train.resolve_pretrained_checkpoint(''), train.OFFICIAL_SWINB_URL)
        weights = os.path.join(self.tmp, 'weights')
        os.makedirs(weights)
        with self.assertRaises(FileNotFoundError):
            train.resolve_pretrained_checkpoint(weights)
        open(os.path.join(weights, 'other.pth'), 'w').close()
        target = os.path.join(weights, 'swin_base_patch4_window7_224.pth')
        open(target, 'w').close()
        self.assertEqual(train.resolve_pretrained_checkpoint(weights), target)
        with self.assertRaises(FileNotFoundError):
            train.resolve_pretrained_checkpoint(os.path.join(self.tmp, 'missing'))

    def test_render_config_replaces_all_placeholders_and_compiles(self):
        args = self._args('--num_classes', '3', '--epochs', '4', '--batch_size', '2',
                          '--learning_rate', '0.0002', '--img_scale', '640,480',
                          '--workers', '0')
        rendered = train.render_config(args)
        self.assertNotIn('{{', rendered)
        self.assertNotIn('}}', rendered)
        compile(rendered, '<swinb_config>', 'exec')
        self.assertIn("type='SwinTransformer'", rendered)
        self.assertIn('embed_dims=128', rendered)
        self.assertIn('depths=[2, 2, 18, 2]', rendered)
        self.assertIn('num_classes=3', rendered)
        self.assertIn('scale=(640, 480)', rendered)
        self.assertIn('batch_size=2', rendered)
        self.assertIn('persistent_workers=False', rendered)
        self.assertIn(os.path.abspath(self.train_ann), rendered)
        self.assertIn(os.path.abspath(self.img_val), rendered)
        self.assertIn('max_epochs=4', rendered)
        self.assertIn('lr=0.0002', rendered)
        self.assertIn('load_from = None', rendered)
        self.assertIn("classes=('class_0', 'class_1', 'class_2')", rendered)

    def test_render_config_escapes_paths(self):
        args = self._args()
        args.train_ann_file = os.path.join(self.tmp, "a'b.json")
        rendered = train.render_config(args)
        compile(rendered, '<swinb_config_escape>', 'exec')

    def test_render_config_custom_template_and_leftover_placeholder_raises(self):
        broken = os.path.join(self.tmp, 'broken.py')
        with open(broken, 'w', encoding='utf-8') as f:
            f.write("unknown = '{{NOT_REPLACED}}'\n")
        with self.assertRaises(ValueError):
            train.render_config(self._args('--config', broken))
        with self.assertRaises(FileNotFoundError):
            train.render_config(self._args('--config', os.path.join(self.tmp, 'no.py')))

    def test_validate_inputs_errors(self):
        args = self._args()
        train.validate_inputs(args, 'train')
        args.train_ann_file = os.path.join(self.tmp, 'missing.json')
        with self.assertRaises(FileNotFoundError):
            train.validate_inputs(args, 'train')
        args = self._args()
        args.eval_img_prefix = os.path.join(self.tmp, 'missing_dir')
        with self.assertRaises(FileNotFoundError):
            train.validate_inputs(args, 'eval')
        args = self._args()
        args.num_classes = 0
        with self.assertRaises(ValueError):
            train.validate_inputs(args, 'train')
        args = self._args()
        args.tools_dir = os.path.join(self.tmp, 'missing_tools')
        with self.assertRaises(FileNotFoundError):
            train.validate_inputs(args, 'train')

    def test_find_latest_checkpoint(self):
        with self.assertRaises(FileNotFoundError):
            train.find_latest_checkpoint(self.output_dir)
        os.makedirs(self.output_dir)
        ckpt1 = os.path.join(self.output_dir, 'epoch_1.pth')
        ckpt2 = os.path.join(self.output_dir, 'epoch_2.pth')
        open(ckpt1, 'w').close()
        open(ckpt2, 'w').close()
        os.utime(ckpt1, (1, 1))
        os.utime(ckpt2, (2, 2))
        self.assertEqual(train.find_latest_checkpoint(self.output_dir), ckpt2)

    def test_run_swinb_with_stub_runner_train_and_eval(self):
        captured = []
        cfg, cmd = train.run_swinb(self._args('--epochs', '2'),
                                   runner=lambda c, **kw: captured.append((c, kw)))
        self.assertEqual(captured[0][0], cmd)
        self.assertEqual(cmd[0], sys.executable)
        self.assertTrue(cmd[1].endswith(os.path.join('tools', 'train.py')))
        self.assertEqual(cmd[2], cfg)
        self.assertIn('--work-dir', cmd)
        self.assertTrue(captured[0][1]['check'])
        rendered = open(cfg, encoding='utf-8').read()
        compile(rendered, '<runtime_cfg>', 'exec')

        ckpt = os.path.join(self.output_dir, 'epoch_2.pth')
        open(ckpt, 'w', encoding='utf-8').write('x')
        cfg_eval, cmd_eval = train.run_swinb(self._args('--mode', 'eval'),
                                             runner=lambda c, **kw: captured.append((c, kw)))
        self.assertTrue(cmd_eval[1].endswith(os.path.join('tools', 'test.py')))
        self.assertIn(ckpt, cmd_eval)
        self.assertIn('load_from = ' + repr(ckpt), open(cfg_eval, encoding='utf-8').read())

    def test_build_command_missing_script_raises(self):
        args = self._args()
        args.tools_dir = os.path.join(self.tmp, 'empty_tools')
        os.makedirs(os.path.join(args.tools_dir, 'tools'))
        with self.assertRaises(FileNotFoundError):
            train.build_command(args, '/tmp/cfg.py')


if __name__ == '__main__':
    unittest.main()
