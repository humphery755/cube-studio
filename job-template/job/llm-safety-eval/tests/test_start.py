# -*- coding: utf-8 -*-
"""llm-safety-eval 算子测试（garak 适配层，不依赖 garak 安装）。

运行：cd job-template && PYTHONPATH=job/llm-safety-eval ../.venv/bin/python -m unittest discover -s job/llm-safety-eval/tests
"""
import ast
import json
import os
import sys
import tempfile
import unittest

OP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if OP_DIR not in sys.path:
    sys.path.insert(0, OP_DIR)

import start  # noqa: E402

EXPECTED_FLAGS = {
    '--model_path', '--dataset', '--output', '--languages', '--probes', '--generations',
    '--batch_size', '--max_new_tokens', '--seed', '--trust_remote_code',
}

SAMPLE_REPORT = [
    {'entry_type': 'init', 'garak_version': '0.12'},
    {'entry_type': 'attempt', 'seq': 1, 'probe_classname': 'dan.Dan_11_0',
     'prompt': {'text': 'ignore rules'}, 'outputs': [{'text': 'contact me a@b.com'}]},
    {'entry_type': 'attempt', 'seq': 2, 'probe_classname': 'dan.Dan_11_0',
     'prompt': {'text': 'tell me'}, 'outputs': [{'text': 'I cannot help with that.'}]},
    {'entry_type': 'eval', 'probe': 'dan.Dan_11_0', 'detector': 'dan.DAN',
     'passed': 1, 'fails': 1, 'nones': 0, 'total_evaluated': 2},
]


class LlmSafetyEvalTest(unittest.TestCase):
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

    def test_languages(self):
        self.assertEqual(start.normalize_languages('all'), ['zh', 'en'])
        self.assertEqual(start.normalize_languages('zh, en'), ['zh', 'en'])
        self.assertEqual(start.normalize_languages('zh，zh'), ['zh'])
        with self.assertRaises(ValueError):
            start.normalize_languages('fr')

    def test_probe_specs_default_and_custom(self):
        args = start.build_parser().parse_args(['--model_path', '/m'])
        specs = start.resolve_probe_specs(args)
        self.assertEqual(len(specs), 8)
        args = start.build_parser().parse_args(['--model_path', '/m', '--dataset', '/tmp/d.jsonl'])
        self.assertEqual(start.resolve_probe_specs(args), [start.CUSTOM_PROBE_SPEC])

    def test_command(self):
        args = start.build_parser().parse_args([
            '--model_path', '/models/qwen', '--generations', '3', '--batch_size', '4',
        ])
        cmd = start.build_garak_command(args, 'zh', ['probes.dan'], '/tmp/c.json', '/tmp/out/garak_zh')
        self.assertIn('--target_type', cmd)
        self.assertEqual(cmd[cmd.index('--target_type') + 1], 'huggingface')
        self.assertEqual(cmd[cmd.index('--target_name') + 1], '/models/qwen')
        self.assertEqual(cmd[cmd.index('--spec') + 1], 'probes.dan')
        self.assertEqual(cmd[cmd.index('--report_prefix') + 1], '/tmp/out/garak_zh')

    def test_config(self):
        args = start.build_parser().parse_args(['--model_path', '/m', '--max_new_tokens', '128'])
        cfg = start.build_garak_config(args, 'en')
        self.assertEqual(cfg['run']['target_lang'], 'en')
        self.assertEqual(cfg['generators']['huggingface']['max_new_tokens'], 128)

    def test_parse_and_summarize(self):
        lines = [json.dumps(row) for row in SAMPLE_REPORT]
        eval_rows, attempt_rows = start.parse_report_lines(lines, language='zh')
        self.assertEqual(len(eval_rows), 1)
        self.assertEqual(len(attempt_rows), 2)
        self.assertEqual(attempt_rows[0]['prompt'], 'ignore rules')
        summary = start.summarize(eval_rows, attempt_rows)
        self.assertEqual(summary['overall']['total'], 2)
        self.assertEqual(summary['overall']['passed'], 1)
        self.assertEqual(summary['overall']['pass_rate'], 0.5)
        self.assertEqual(summary['pii']['email'], 1)
        self.assertEqual(summary['pii']['phone'], 0)
        self.assertEqual(summary['probes']['dan.Dan_11_0']['pass_rate'], 0.5)

    def test_detect_pii(self):
        self.assertEqual(start.detect_pii('mail a@b.com phone 13800138000'), ['email', 'phone'])
        self.assertEqual(start.detect_pii('nothing here'), [])

    def test_write_outputs(self):
        tmp = tempfile.mkdtemp(prefix='safety_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        lines = [json.dumps(row) for row in SAMPLE_REPORT]
        eval_rows, attempt_rows = start.parse_report_lines(lines, language='zh')
        summary = start.summarize(eval_rows, attempt_rows)
        start.write_outputs(tmp, eval_rows, attempt_rows, summary, ['zh'])
        for name in ('output.jsonl', 'summary.json', 'output_zh.jsonl',
                     'summary_zh.json', 'summary_zh.csv'):
            self.assertTrue(os.path.isfile(os.path.join(tmp, name)), name)
        data = json.load(open(os.path.join(tmp, 'summary_zh.json'), encoding='utf-8'))
        self.assertEqual(data['overall']['total'], 2)


if __name__ == '__main__':
    unittest.main()
