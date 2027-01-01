# -*- coding: utf-8 -*-
"""WP-F2b 传统 ML / 特征算子种子契约测试（零 DB 依赖）。

校验补丁 `docs/superpowers/plans/patches/2027-01-01-f2b.json`：
- 补丁键必须在原种子 `myapp/init/init-job-template.json` 中存在，且集合与 12 算子一一对应；
- gitpath 指向 `/job-template/job/<目录>` 且目录存在，job_template_command 的运行文件存在；
- launcher.py AST 解析的 argparse 参数集合 == 补丁 args 全集；
- job_template_describe 无「商业版/企业版」、expand 无 enterprise 标记；
- force_update 为真；project_name 保持原分组；image_name 与 build.sh 产物（tag 20270101）一致。

运行：.venv/bin/python myapp/tests/admin/test_operator_seeds_f2b.py
"""
import ast
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SEEDS_PATH = os.path.join(ROOT, 'myapp', 'init', 'init-job-template.json')
PATCH_PATH = os.path.join(ROOT, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f2b.json')
JOB_ROOT = os.path.join(ROOT, 'job-template', 'job')
DEFAULT_HUB = 'ccr.ccs.tencentyun.com/cube-studio'
TAG = '20270101'

# 种子模板键 → 算子目录
EXPECTED_TEMPLATES = {
    'crf': 'crf',
    'fm': 'fm',
    'hmm': 'hmm',
    'mcmc': 'mcmc',
    'mem': 'mem',
    'svd': 'svd',
    'svm': 'svm',
    'apriori': 'apriori',
    'mst': 'mst',
    'clustering': 'clustering',
    'feature': 'feature',
    'model-compression': 'model_compression',
}


def flatten_args(entry):
    args = {}
    for group_args in (entry.get('job_template_args') or {}).values():
        args.update(group_args)
    return args


def read_text(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def ast_add_argument_names(script_path):
    """AST 解析脚本里 argparse add_argument('--xxx') 声明的参数名全集。"""
    tree = ast.parse(read_text(script_path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument':
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str) and node.args[0].value.startswith('--'):
                names.add(node.args[0].value)
    return names


def buildsh_image(path):
    """从 build.sh 解析镜像产物名（兼容 $hubhost / ${HUBHOST:-...} 写法）。"""
    text = read_text(path)
    match = re.search(r'docker build[^\n]*\s-t\s+([^\s\\]+)', text)
    if not match:
        return None
    image = match.group(1).strip('"\'')
    for prefix in ('$hubhost', '${hubhost}', '$HUBHOST', '${HUBHOST}'):
        if image.startswith(prefix):
            return DEFAULT_HUB + image[len(prefix):]
    return image


class OperatorSeedsF2bTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SEEDS_PATH, encoding='utf-8') as f:
            cls.seeds = json.load(f)
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)

    def test_patch_keys_exist_in_seeds_and_match_expected(self):
        self.assertEqual(set(self.patch), set(EXPECTED_TEMPLATES))
        for key in self.patch:
            self.assertIn(key, self.seeds, '补丁键 %s 不存在于原种子' % key)

    def test_gitpath_dir_and_command_file_exist(self):
        for key, dirname in EXPECTED_TEMPLATES.items():
            entry = self.patch[key]
            self.assertEqual(entry['gitpath'], '/job-template/job/%s' % dirname, key)
            dir_path = os.path.join(JOB_ROOT, dirname)
            self.assertTrue(os.path.isdir(dir_path), '%s gitpath 目录不存在: %s' % (key, dir_path))
            command = entry['job_template_command']
            self.assertTrue(command.startswith('python3 '), '%s command=%r' % (key, command))
            run_file = command.split()[1]
            self.assertTrue(os.path.isfile(os.path.join(dir_path, run_file)),
                            '%s 缺运行文件 %s' % (key, run_file))
            self.assertTrue(os.path.isfile(os.path.join(dir_path, 'Dockerfile')), key)
            self.assertTrue(os.path.isfile(os.path.join(dir_path, 'build.sh')), key)
            self.assertTrue(os.path.isfile(os.path.join(dir_path, 'README.md')), key)

    def test_argparse_matches_patch_args(self):
        for key, dirname in EXPECTED_TEMPLATES.items():
            entry = self.patch[key]
            patch_args = set(flatten_args(entry))
            self.assertTrue(patch_args, '%s 补丁 args 为空' % key)
            declared = ast_add_argument_names(os.path.join(JOB_ROOT, dirname, 'launcher.py'))
            self.assertEqual(declared, patch_args,
                             '%s argparse 与补丁参数不一致: 仅脚本=%s 仅补丁=%s' % (
                                 key, sorted(declared - patch_args), sorted(patch_args - declared)))

    def test_arg_specs_are_well_formed(self):
        allowed_types = {'int', 'bool', 'str', 'text', 'enum', 'float', 'multiple', 'dict', 'list', 'file', 'json'}
        for key in self.patch:
            for arg_name, spec in flatten_args(self.patch[key]).items():
                ctx = '%s/%s' % (key, arg_name)
                self.assertIn(spec['type'], allowed_types, ctx)
                self.assertTrue(spec['label'], ctx)
                self.assertIn(spec['require'], (0, 1), ctx)
                self.assertIsInstance(spec['choice'], list, ctx)
                if spec['type'] == 'enum':
                    self.assertTrue(spec['choice'], ctx)
                    self.assertEqual(spec['default'], spec['choice'][0], ctx)
                else:
                    self.assertEqual(spec['choice'], [], ctx)

    def test_no_commercial_marks_and_force_update(self):
        for key in self.patch:
            entry = self.patch[key]
            self.assertTrue(entry.get('force_update'), '%s 缺 force_update' % key)
            describe = entry['job_template_describe']
            self.assertNotIn('商业版', describe, key)
            self.assertNotIn('企业版', describe, key)
            expand = entry.get('job_template_expand') or {}
            self.assertNotIn('enterprise', expand, key)
            self.assertNotIn('enterprise', json.dumps(expand, ensure_ascii=False).lower(), key)
            self.assertEqual(expand.get('help_url'), entry['gitpath'], key)
            self.assertEqual(entry['job_template_name'], key, key)
            self.assertEqual(entry['project_name'], self.seeds[key]['project_name'], key)

    def test_image_name_matches_buildsh(self):
        for key, dirname in EXPECTED_TEMPLATES.items():
            entry = self.patch[key]
            buildsh = os.path.join(JOB_ROOT, dirname, 'build.sh')
            text = read_text(buildsh)
            self.assertIn('hubhost=${HUBHOST:-', text, key)
            self.assertIn('docker build --network=host', text, key)
            image = buildsh_image(buildsh)
            self.assertIsNotNone(image, '%s build.sh 未解析到镜像名' % key)
            self.assertEqual(entry['image_name'], image,
                             '%s 种子镜像 %s 与 build.sh 产物 %s 不一致' % (key, entry['image_name'], image))
            tag_match = re.search(r':(\d{8})$', image)
            self.assertIsNotNone(tag_match, '%s 镜像 tag 非日期风格: %s' % (key, image))
            self.assertEqual(tag_match.group(1), TAG, key)

    def test_launchers_have_no_commercial_marks(self):
        # 目录 README/入口不应携带商业版标记（开源可复用）
        for dirname in EXPECTED_TEMPLATES.values():
            for name in ('README.md', 'launcher.py'):
                text = read_text(os.path.join(JOB_ROOT, dirname, name))
                self.assertNotIn('商业版', text, '%s/%s' % (dirname, name))


if __name__ == '__main__':
    unittest.main()
