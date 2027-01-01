"""DTower 双塔召回模型（上游 DSSM 实现） CLI 契约测试：AST 解析 launcher.py 的 argparse 参数，与种子补丁 args 全集对齐。"""
import ast
import json
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_OP_DIR = os.path.dirname(_DIR)
_REPO = os.path.abspath(os.path.join(_DIR, '..', '..', '..', '..'))
_PATCH = os.path.join(_REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f2c.json')
for _path in (os.path.dirname(_OP_DIR), _OP_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import launcher


def declared_options(path):
    tree = ast.parse(open(path, encoding='utf-8').read(), filename=path)
    options = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_argument':
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                if node.args[0].value.startswith('--'):
                    options.add(node.args[0].value)
    return options


class DtowerCliContractTest(unittest.TestCase):
    def test_argparse_matches_seed_patch(self):
        with open(_PATCH, encoding='utf-8') as handle:
            patch = json.load(handle)
        self.assertIn('dtower', patch)
        entry = patch['dtower']
        seed_args = set()
        for group in entry['job_template_args'].values():
            seed_args.update(group)
        self.assertEqual(declared_options(os.path.join(_OP_DIR, 'launcher.py')), seed_args)

    def test_parser_has_required_core_options(self):
        options = declared_options(os.path.join(_OP_DIR, 'launcher.py'))
        for required in ('--mode', '--model_name', '--dataset_path', '--output_dir',
                         '--epochs', '--batch_size', '--learning_rate', '--embedding_dim', '--hidden_dims'):
            self.assertIn(required, options)
        args = launcher.build_parser().parse_args([])
        self.assertEqual(args.mode, 'train')
        self.assertEqual(args.model_name, 'dtower')


if __name__ == '__main__':
    unittest.main()
