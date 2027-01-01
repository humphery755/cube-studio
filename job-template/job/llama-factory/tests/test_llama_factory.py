# -*- coding: utf-8 -*-
"""llama-factory 算子测试：argparse 参数契约 + 上游配置映射（不依赖 torch/LLaMA-Factory）。

运行：cd job-template && PYTHONPATH=job/llama-factory ../.venv/bin/python -m unittest discover -s job/llama-factory/tests
"""
import ast
import importlib.util
import os
import sys
import tempfile
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import cube_common  # noqa: E402


def load_script(name):
    path = os.path.join(OP_DIR, name + '.py')
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def script_flags(name):
    tree = ast.parse(open(os.path.join(OP_DIR, name + '.py'), encoding='utf-8').read())
    flags = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                flags.add(arg.value)
    return flags


SFT_FLAGS = {
    '--stage', '--do_train', '--model_name', '--model_path', '--dataset', '--template',
    '--finetuning_type', '--lora_target', '--output_dir', '--per_device_train_batch_size',
    '--gradient_accumulation_steps', '--lr_scheduler_type', '--logging_steps', '--save_steps',
    '--learning_rate', '--num_train_epochs', '--max_samples', '--max_grad_norm',
    '--quantization_bit', '--fp16', '--merge_lora',
}
EVAL_FLAGS = {
    '--model_path', '--adapter_model_path', '--finetuning_type', '--task', '--template',
    '--lang', '--n_shot', '--output_dir', '--batch_size',
}


class ArgparseContractTest(unittest.TestCase):
    def test_sft_script_flags(self):
        start = load_script('start')
        self.assertEqual(script_flags('start'), SFT_FLAGS)
        args = start.build_parser().parse_args([])
        self.assertEqual(args.stage, 'sft')
        self.assertEqual(args.model_name, 'deepseek-ai/DeepSeek-R1-Distill-Qwen-7B')
        self.assertEqual(args.template, 'deepseek3')
        self.assertEqual(args.finetuning_type, 'lora')
        self.assertEqual(args.max_samples, 300)
        self.assertEqual(args.num_train_epochs, 3)
        self.assertTrue(args.fp16)
        self.assertFalse(args.merge_lora)

    def test_ppo_adds_rm_lora_path(self):
        ppo = load_script('start-ppo')
        self.assertEqual(script_flags('start-ppo'), SFT_FLAGS | {'--model_rm_lora_path'})
        args = ppo.build_parser().parse_args([])
        self.assertEqual(args.stage, 'ppo')
        self.assertEqual(args.model_rm_lora_path, '')

    def test_reward_defaults(self):
        reward = load_script('start-reward')
        self.assertEqual(script_flags('start-reward'), SFT_FLAGS)
        args = reward.build_parser().parse_args([])
        self.assertEqual(args.stage, 'rm')
        self.assertEqual(args.dataset, 'dpo_zh_demo')

    def test_eval_script_flags(self):
        ev = load_script('start-eval')
        self.assertEqual(script_flags('start-eval'), EVAL_FLAGS)
        args = ev.build_parser().parse_args([])
        self.assertEqual(args.task, 'cmmlu_test')
        self.assertEqual(args.template, 'fewshot')
        self.assertEqual(args.lang, 'zh')
        self.assertEqual(args.n_shot, 5)


class ConfigMappingTest(unittest.TestCase):
    def test_train_config_defaults(self):
        start = load_script('start')
        args = start.build_parser().parse_args(['--output_dir', '/tmp/out'])
        cfg = cube_common.build_train_config(args)
        self.assertEqual(cfg['stage'], 'sft')
        self.assertEqual(cfg['model_name_or_path'], 'deepseek-ai/DeepSeek-R1-Distill-Qwen-7B')
        self.assertEqual(cfg['learning_rate'], 5e-5)
        self.assertEqual(cfg['max_samples'], 300)
        self.assertNotIn('quantization_bit', cfg)

    def test_model_path_overrides_model_name_and_quantization(self):
        start = load_script('start')
        args = start.build_parser().parse_args([
            '--model_name', 'ignored', '--model_path', '/models/base',
            '--quantization_bit', '4', '--max_samples', '0',
        ])
        cfg = cube_common.build_train_config(args)
        self.assertEqual(cfg['model_name_or_path'], '/models/base')
        self.assertEqual(cfg['quantization_bit'], 4)
        self.assertNotIn('max_samples', cfg)

    def test_ppo_reward_lora_mapping(self):
        ppo = load_script('start-ppo')
        args = ppo.build_parser().parse_args([
            '--model_path', '/models/base', '--model_rm_lora_path', '/models/rm_lora',
        ])
        cfg = cube_common.build_train_config(args)
        self.assertEqual(cfg['stage'], 'ppo')
        self.assertEqual(cfg['reward_model'], '/models/base')
        self.assertEqual(cfg['reward_model_adapters'], '/models/rm_lora')
        self.assertEqual(cfg['reward_model_type'], 'lora')

    def test_merge_lora_requires_lora_finetuning(self):
        start = load_script('start')
        args = start.build_parser().parse_args([
            '--finetuning_type', 'full', '--merge_lora', 'true',
        ])
        with self.assertRaises(ValueError):
            cube_common.build_export_config(args)

    def test_export_config(self):
        start = load_script('start')
        args = start.build_parser().parse_args([
            '--model_path', '/models/base', '--output_dir', '/tmp/ckpt',
        ])
        cfg = cube_common.build_export_config(args)
        self.assertEqual(cfg['adapter_name_or_path'], '/tmp/ckpt')
        self.assertEqual(cfg['export_dir'], '/tmp/ckpt_merged')

    def test_eval_config(self):
        ev = load_script('start-eval')
        args = ev.build_parser().parse_args([
            '--model_path', '/models/base', '--adapter_model_path', '/tmp/lora',
            '--output_dir', '/tmp/eval',
        ])
        cfg = cube_common.build_eval_config(args)
        self.assertEqual(cfg['model_name_or_path'], '/models/base')
        self.assertEqual(cfg['adapter_name_or_path'], '/tmp/lora')
        self.assertEqual(cfg['save_dir'], '/tmp/eval')
        self.assertEqual(cfg['task'], 'cmmlu_test')

    def test_write_config_json_roundtrip(self):
        tmp = tempfile.mkdtemp(prefix='lf_cfg_')
        self.addCleanup(lambda: os.remove(os.path.join(tmp, 'c.json')))
        path = cube_common.write_config({'stage': 'sft'}, os.path.join(tmp, 'c.json'))
        import json
        self.assertEqual(json.load(open(path, encoding='utf-8')), {'stage': 'sft'})


if __name__ == '__main__':
    unittest.main()
