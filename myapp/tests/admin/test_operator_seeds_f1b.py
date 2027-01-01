# -*- coding: utf-8 -*-
"""WP-F1b 大模型工程算子种子契约测试。

校验 docs/superpowers/plans/patches/2027-01-01-f1b.json：
- 补丁键都在原种子 init-job-template.json 中存在，且覆盖 F1b 全部 20 个模板；
- gitpath 指向真实算子目录（Dockerfile/build.sh/README.md/tests 齐全）；
- job_template_command 指向真实入口文件，入口 argparse 参数集合 == 补丁 args 全集；
- describe 无「商业版/企业版」、expand 无 enterprise；force_update 为真；
- image_name 与 build.sh 产物（tag 20270101）一致；project_name 保持原分组。

直接执行：.venv/bin/python myapp/tests/admin/test_operator_seeds_f1b.py
"""
import ast
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SEEDS_PATH = os.path.join(REPO, 'myapp', 'init', 'init-job-template.json')
PATCH_PATH = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f1b.json')
JOB_DIR = os.path.join(REPO, 'job-template', 'job')

EXPECTED_TEMPLATES = {
    'deepseek', 'llama-factory-sft', 'llama-factory-reward', 'llama-factory-ppo',
    'llama-factory-eval', 'llama-factory', 'chatglm4', 'qwen2', 'llama3', 'opencompass',
    'llm-evaluation', 'llm-safety-eval', 'llm-benchmark', 'llm-quantization', 'llm-prune',
    'llm-distillation', 'model-quantization', 'model-distillation', 'chatgpt', 'aigc',
}
EXPECTED_DIRS = {
    'llama-factory', 'llama_factory', 'llama3', 'opencompass', 'llm-evaluation',
    'llm-safety-eval', 'llm-benchmark', 'llm-quantization', 'llm-prune',
    'llm-distillation', 'model-quantization', 'model-distillation', 'chatgpt', 'aigc',
}


def flatten_args(entry):
    args = {}
    for _group, group_args in (entry.get('job_template_args') or {}).items():
        args.update(group_args)
    return args


def script_flags(script_path):
    tree = ast.parse(open(script_path, encoding='utf-8').read())
    flags = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                flags.add(arg.value)
    return flags


def image_from_buildsh(path):
    text = open(path, encoding='utf-8').read()
    m = re.search(r'hubhost=\$\{HUBHOST:-([^}]+)\}', text)
    if not m:
        return None
    m2 = re.search(r'docker build[^\n]*\s-t\s+"?\$hubhost/([^\s"]+)"?', text)
    if not m2:
        return None
    return m.group(1) + '/' + m2.group(1)


class OperatorSeedsF1bTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SEEDS_PATH, encoding='utf-8') as handle:
            cls.seeds = json.load(handle)
        with open(PATCH_PATH, encoding='utf-8') as handle:
            cls.patch = json.load(handle)

    def test_patch_keys_exist_and_cover_f1b(self):
        self.assertEqual(set(self.patch), EXPECTED_TEMPLATES)
        for key in self.patch:
            self.assertIn(key, self.seeds, '补丁键 %s 不在原种子中' % key)

    def test_operator_dirs_complete(self):
        for directory in sorted(EXPECTED_DIRS):
            op_dir = os.path.join(JOB_DIR, directory)
            self.assertTrue(os.path.isdir(op_dir), '算子目录缺失: %s' % directory)
            for name in ('Dockerfile', 'build.sh', 'README.md'):
                self.assertTrue(os.path.isfile(os.path.join(op_dir, name)),
                                '%s 缺 %s' % (directory, name))
            tests_dir = os.path.join(op_dir, 'tests')
            self.assertTrue(os.path.isdir(tests_dir), '%s 缺 tests/' % directory)
            test_files = [f for f in os.listdir(tests_dir) if f.startswith('test_') and f.endswith('.py')]
            self.assertTrue(test_files, '%s/tests 无测试文件' % directory)

    def test_each_entry_contract(self):
        for key, entry in sorted(self.patch.items()):
            original = self.seeds[key]
            self.assertTrue(entry.get('force_update'), '%s 缺 force_update' % key)
            self.assertEqual(entry.get('project_name'), original.get('project_name'),
                             '%s project_name 被改动' % key)

            gitpath = entry.get('gitpath', '')
            self.assertTrue(gitpath.startswith('/job-template/job/'), '%s gitpath=%r' % (key, gitpath))
            directory = gitpath.rsplit('/', 1)[-1]
            op_dir = os.path.join(REPO, gitpath.lstrip('/'))
            self.assertTrue(os.path.isdir(op_dir), '%s gitpath 目录不存在: %s' % (key, gitpath))

            command = entry.get('job_template_command', '')
            parts = command.split()
            self.assertGreaterEqual(len(parts), 2, '%s command=%r' % (key, command))
            script_name = parts[-1]
            script_path = os.path.join(op_dir, script_name)
            self.assertTrue(os.path.isfile(script_path), '%s 入口文件不存在: %s' % (key, script_path))

            args = flatten_args(entry)
            self.assertTrue(args, '%s args 为空' % key)
            flags = script_flags(script_path)
            self.assertEqual(set(args), flags,
                             '%s 种子参数与 %s argparse 不一致: 缺少=%s 多余=%s'
                             % (key, script_name, sorted(flags - set(args)), sorted(set(args) - flags)))
            for flag, spec in args.items():
                self.assertIn('type', spec, '%s.%s 缺 type' % (key, flag))
                self.assertIn('default', spec, '%s.%s 缺 default' % (key, flag))

            describe = entry.get('job_template_describe', '')
            for mark in ('商业版', '企业版'):
                self.assertNotIn(mark, describe, '%s describe 含 %s' % (key, mark))
            expand = entry.get('job_template_expand') or {}
            self.assertNotIn('enterprise', expand, '%s expand 仍含 enterprise' % key)
            self.assertEqual(expand.get('help_url'), gitpath, '%s help_url 未指向 gitpath' % key)

            buildsh = os.path.join(op_dir, 'build.sh')
            build_text = open(buildsh, encoding='utf-8').read()
            self.assertIn('docker build --network=host', build_text, '%s build.sh 缺 --network=host' % key)
            image = image_from_buildsh(buildsh)
            self.assertIsNotNone(image, '%s build.sh 未按 hubhost 约定声明产物' % key)
            self.assertEqual(entry.get('image_name'), image,
                             '%s 种子 image_name=%s 与 build.sh=%s 不一致'
                             % (key, entry.get('image_name'), image))
            self.assertTrue(image.endswith(':20270101'), '%s 镜像 tag 非 20270101: %s' % (key, image))
            self.assertTrue(entry.get('job_template_workdir'), '%s 缺 workdir' % key)


if __name__ == '__main__':
    unittest.main()
