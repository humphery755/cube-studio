# -*- coding: utf-8 -*-
"""llm-evaluation 算子测试（命令行构造与报告汇总，不依赖 lm_eval 安装）。

运行：cd job-template && PYTHONPATH=job/llm-evaluation ../.venv/bin/python -m unittest discover -s job/llm-evaluation/tests
"""
import ast
import os
import sys
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import start  # noqa: E402

EXPECTED_FLAGS = {
    '--model_path', '--model_endpoint', '--model_name', '--api_key', '--eval_dataset',
    '--metrics', '--output_dir', '--batch_size', '--num_fewshot', '--limit',
    '--max_new_tokens', '--device', '--dtype', '--trust_remote_code', '--num_concurrent',
    '--apply_chat_template',
}

SAMPLE_RESULTS = {
    'results': {
        'gsm8k': {'alias': 'gsm8k', 'acc,none': 0.51, 'acc_stderr,none': 0.02, 'exact_match,none': 0.4},
        'mmlu': {'alias': 'mmlu', 'acc,none': 0.62},
    }
}


class LlmEvaluationTest(unittest.TestCase):
    def test_flags(self):
        tree = ast.parse(open(os.path.join(OP_DIR, 'start.py'), encoding='utf-8').read())
        flags = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == 'add_argument' and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    flags.add(arg.value)
        self.assertEqual(flags, EXPECTED_FLAGS)

    def test_hf_command(self):
        args = start.build_parser().parse_args([
            '--model_path', '/models/qwen', '--eval_dataset', 'gsm8k,mmlu',
            '--limit', '10', '--num_fewshot', '5', '--output_dir', '/tmp/out',
        ])
        cmd = start.build_lm_eval_command(args)
        self.assertIn('--model', cmd)
        self.assertEqual(cmd[cmd.index('--model') + 1], 'hf')
        model_args = cmd[cmd.index('--model_args') + 1]
        self.assertIn('pretrained=/models/qwen', model_args)
        self.assertIn('trust_remote_code=True', model_args)
        self.assertEqual(cmd[cmd.index('--tasks') + 1:cmd.index('--tasks') + 3], ['gsm8k', 'mmlu'])
        self.assertIn('--limit', cmd)
        self.assertEqual(cmd[cmd.index('--limit') + 1], '10')
        self.assertIn('max_new_tokens=1024', cmd[cmd.index('--gen_kwargs') + 1])

    def test_endpoint_command(self):
        args = start.build_parser().parse_args([
            '--model_endpoint', 'http://svc:8000/v1', '--model_name', 'qwen',
            '--model_path', '/models/qwen', '--num_concurrent', '8',
        ])
        cmd = start.build_lm_eval_command(args)
        self.assertEqual(cmd[cmd.index('--model') + 1], 'local-chat-completions')
        model_args = cmd[cmd.index('--model_args') + 1]
        self.assertIn('base_url=http://svc:8000/v1', model_args)
        self.assertIn('num_concurrent=8', model_args)

    def test_requires_model_source(self):
        args = start.build_parser().parse_args([])
        with self.assertRaises(ValueError):
            start.build_lm_eval_command(args)

    def test_summarize_all(self):
        summary = start.summarize_results(SAMPLE_RESULTS)
        self.assertNotIn('alias', summary['gsm8k'])
        self.assertEqual(summary['gsm8k']['acc,none'], 0.51)
        self.assertEqual(summary['mmlu']['acc,none'], 0.62)

    def test_summarize_filter(self):
        summary = start.summarize_results(SAMPLE_RESULTS, 'acc')
        self.assertEqual(set(summary['gsm8k']), {'acc,none'})
        summary = start.summarize_results(SAMPLE_RESULTS, 'acc,exact_match')
        self.assertEqual(set(summary['gsm8k']), {'acc,none', 'exact_match,none'})

    def test_markdown_report(self):
        markdown = start.render_markdown(start.summarize_results(SAMPLE_RESULTS, 'acc'))
        self.assertIn('# 大模型评测报告', markdown)
        self.assertIn('| gsm8k | acc,none | 0.51 |', markdown)

    def test_split_csv_chinese_comma(self):
        self.assertEqual(start.split_csv('a，b'), ['a', 'b'])


if __name__ == '__main__':
    unittest.main()
