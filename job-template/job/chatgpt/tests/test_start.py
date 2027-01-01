# -*- coding: utf-8 -*-
"""chatgpt 算子测试（输入解析与请求构造，不依赖 openai SDK）。

运行：cd job-template && PYTHONPATH=job/chatgpt ../.venv/bin/python -m unittest discover -s job/chatgpt/tests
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
    '--api_base', '--api_key', '--model', '--input_file', '--input_field', '--prompt',
    '--output_file', '--system_prompt', '--temperature', '--top_p', '--max_tokens',
    '--n', '--concurrency', '--max_retries', '--request_timeout',
}


class ChatgptTest(unittest.TestCase):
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

    def test_defaults(self):
        args = start.build_parser().parse_args([])
        self.assertEqual(args.model, 'gpt-3.5-turbo')
        self.assertEqual(args.concurrency, 4)
        self.assertEqual(args.output_file, 'chatgpt_output.jsonl')

    def test_load_prompts_single(self):
        self.assertEqual(start.load_prompts('', 'hi', 'prompt'), ['hi'])

    def test_load_prompts_files(self):
        tmp = tempfile.mkdtemp(prefix='chatgpt_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        txt = os.path.join(tmp, 'in.txt')
        with open(txt, 'w', encoding='utf-8') as handle:
            handle.write('a\nb\n')
        self.assertEqual(start.load_prompts(txt, '', 'prompt'), ['a', 'b'])
        jsonl = os.path.join(tmp, 'in.jsonl')
        with open(jsonl, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps({'q': 'x'}) + '\n')
        self.assertEqual(start.load_prompts(jsonl, '', 'q'), ['x'])
        with self.assertRaises(ValueError):
            start.load_prompts(jsonl, '', 'prompt')
        with self.assertRaises(FileNotFoundError):
            start.load_prompts(os.path.join(tmp, 'missing.jsonl'), '', 'prompt')

    def test_messages_and_request(self):
        args = start.build_parser().parse_args(['--model', 'qwen', '--max_tokens', '64', '--n', '2'])
        msgs = start.build_chat_messages('sys', 'hello')
        self.assertEqual(msgs, [{'role': 'system', 'content': 'sys'},
                                {'role': 'user', 'content': 'hello'}])
        self.assertEqual(start.build_chat_messages('', 'hello'),
                         [{'role': 'user', 'content': 'hello'}])
        kwargs = start.build_request_kwargs(args, 'hello')
        self.assertEqual(kwargs['model'], 'qwen')
        self.assertEqual(kwargs['max_tokens'], 64)
        self.assertEqual(kwargs['n'], 2)
        self.assertEqual(kwargs['messages'][-1]['content'], 'hello')

    def test_resolve_api_key(self):
        args = start.build_parser().parse_args(['--api_key', 'sk-test'])
        self.assertEqual(start.resolve_api_key(args), 'sk-test')
        args = start.build_parser().parse_args([])
        old = os.environ.pop('OPENAI_API_KEY', None)
        try:
            with self.assertRaises(ValueError):
                start.resolve_api_key(args)
        finally:
            if old is not None:
                os.environ['OPENAI_API_KEY'] = old


if __name__ == '__main__':
    unittest.main()
