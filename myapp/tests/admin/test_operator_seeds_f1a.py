# -*- coding: utf-8 -*-
"""WP-F1a 分布式框架算子种子契约测试（零 DB 依赖）。

加载补丁 docs/superpowers/plans/patches/2027-01-01-f1a.json 与 init-job-template.json，
校验每个算子的种子元数据、入口脚本 argparse 参数、目录产物与 build.sh 镜像 tag。

运行：.venv/bin/python myapp/tests/admin/test_operator_seeds_f1a.py
"""
import ast
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
PATCH_PATH = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f1a.json')
SEEDS_PATH = os.path.join(REPO, 'myapp', 'init', 'init-job-template.json')
JOB_DIR = os.path.join(REPO, 'job-template', 'job')

EXPECTED_TEMPLATES = {
    'mindspore', 'mindformers', 'megatron', 'deepspeed', 'colossalai', 'mpi',
    'megatron-lm', 'fairscale', 'parallel-formers', 'alpa', 'hivemind', 'oneflow', 'baichuan2',
}
ALLOWED_TYPES = {'int', 'str', 'text', 'bool', 'enum', 'float', 'multiple', 'dict', 'list', 'file', 'json'}
IMAGE_TAG = '20270101'


def flatten_args(entry):
    args = {}
    for group, group_args in (entry.get('job_template_args') or {}).items():
        args.update(group_args)
    return args


def parse_argparse_specs(script_path):
    """AST 解析入口脚本 add_argument('--xxx', type=..., default=..., required=...) 声明。"""
    with open(script_path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), filename=script_path)
    # 解析模块级字面量常量（如 DEFAULT_IMAGE = '...'），供 default=DEFAULT_IMAGE 这类写法求值
    constants = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant):
            constants[node.targets[0].id] = node.value.value
    specs = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'add_argument'):
            continue
        if not node.args or not isinstance(node.args[0], ast.Constant):
            continue
        name = node.args[0].value
        if not (isinstance(name, str) and name.startswith('--')):
            continue
        keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        arg_type = 'str'
        if 'type' in keywords and isinstance(keywords['type'], ast.Name):
            arg_type = keywords['type'].id
        default = None
        if 'default' in keywords:
            default_node = keywords['default']
            if isinstance(default_node, ast.Name):
                if default_node.id not in constants:
                    raise AssertionError('%s 默认值引用未知常量 %s' % (script_path, default_node.id))
                default = constants[default_node.id]
            else:
                default = ast.literal_eval(default_node)
        required = False
        if 'required' in keywords:
            required = ast.literal_eval(keywords['required'])
        specs[name] = {'type': arg_type, 'default': default, 'required': required}
    return specs


def build_image_from_buildsh(buildsh_path):
    with open(buildsh_path, encoding='utf-8') as f:
        text = f.read()
    hub_match = re.search(r'hubhost=\$\{HUBHOST:-([^}]+)\}', text)
    if not hub_match:
        raise AssertionError('%s 缺少 hubhost=${HUBHOST:-...} 定义' % buildsh_path)
    build_match = re.search(r'docker build[^\n]*\s-t\s+(\S+)', text)
    if not build_match:
        raise AssertionError('%s 缺少 docker build --network=host -t' % buildsh_path)
    image = build_match.group(1).strip('"\'')
    if image.startswith('$hubhost/'):
        image = hub_match.group(1) + '/' + image[len('$hubhost/'):]
    return image, text


class OperatorSeedsF1aTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)
        with open(SEEDS_PATH, encoding='utf-8') as f:
            cls.seeds = json.load(f)

    def test_patch_template_keys_match_expected_and_exist_in_seed(self):
        self.assertEqual(set(self.patch), EXPECTED_TEMPLATES)
        for key in self.patch:
            self.assertIn(key, self.seeds, '补丁键 %s 不在 init-job-template.json 中' % key)

    def test_force_update_and_metadata(self):
        for key, entry in self.patch.items():
            self.assertIs(entry.get('force_update'), True, '%s 缺 force_update' % key)
            self.assertEqual(entry['job_template_name'], key)
            self.assertEqual(entry['project_name'], self.seeds[key]['project_name'],
                             '%s project_name 未保持原分组' % key)
            self.assertEqual(entry['job_template_account'], 'kubeflow-pipeline', key)
            self.assertIsInstance(entry['job_template_volume'], str, key)
            env = entry['job_template_env']
            for needed in ('TASK_RESOURCE_CPU=', 'TASK_RESOURCE_MEMORY=', 'TASK_RESOURCE_GPU='):
                self.assertIn(needed, env, '%s 环境变量缺 %s' % (key, needed))

    def test_no_commercial_marks(self):
        for key, entry in self.patch.items():
            describe = entry['job_template_describe']
            self.assertNotIn('商业版', describe, key)
            self.assertNotIn('企业版', describe, key)
            self.assertIn('镜像需先执行 build.sh 构建推仓', describe, key)
            expand = entry['job_template_expand']
            self.assertNotIn('enterprise', expand, key)
            self.assertNotIn('enterprise', json.dumps(expand, ensure_ascii=False).lower(), key)

    def test_gitpath_and_deliverables_exist(self):
        for key, entry in self.patch.items():
            dir_name = entry['gitpath'].split('/job-template/job/')[-1]
            self.assertEqual(entry['gitpath'], '/job-template/job/%s' % dir_name, key)
            dir_path = os.path.join(JOB_DIR, dir_name)
            self.assertTrue(os.path.isdir(dir_path), '%s 的 gitpath 目录不存在: %s' % (key, dir_path))
            for filename in ('Dockerfile', 'build.sh', 'README.md'):
                self.assertTrue(os.path.isfile(os.path.join(dir_path, filename)),
                                '%s 缺 %s' % (key, filename))
            tests_dir = os.path.join(dir_path, 'tests')
            self.assertTrue(os.path.isdir(tests_dir), '%s 缺 tests/ 目录' % key)
            self.assertTrue([f for f in os.listdir(tests_dir) if f.startswith('test_') and f.endswith('.py')],
                            '%s 的 tests/ 无测试文件' % key)

    def test_command_points_to_real_entry_script(self):
        for key, entry in self.patch.items():
            dir_name = entry['gitpath'].split('/job-template/job/')[-1]
            dir_path = os.path.join(JOB_DIR, dir_name)
            tokens = entry['job_template_command'].split()
            self.assertGreaterEqual(len(tokens), 2, '%s command 应形如 python3 <script>' % key)
            self.assertIn(tokens[0], ('python', 'python3'), key)
            script = tokens[1]
            self.assertTrue(script.endswith('.py'), '%s 入口脚本非 .py: %s' % (key, script))
            self.assertTrue(os.path.isfile(os.path.join(dir_path, script)),
                            '%s 的入口脚本不存在: %s/%s' % (key, dir_path, script))
            self.assertEqual(entry['job_template_expand'].get('help_url'),
                             '/job-template/job/%s' % dir_name, key)

    def test_entry_argparse_matches_patch_args(self):
        for key, entry in self.patch.items():
            dir_name = entry['gitpath'].split('/job-template/job/')[-1]
            dir_path = os.path.join(JOB_DIR, dir_name)
            script = entry['job_template_command'].split()[1]
            declared = parse_argparse_specs(os.path.join(dir_path, script))
            schema = flatten_args(entry)
            self.assertEqual(set(schema), set(declared),
                             '%s 补丁参数与 %s argparse 不一致: patch=%s declared=%s'
                             % (key, script, sorted(schema), sorted(declared)))
            self.assertTrue(schema, '%s 的 args 为空' % key)
            for name, spec in schema.items():
                ctx = '%s/%s' % (key, name)
                self.assertIn(spec['type'], ALLOWED_TYPES, ctx)
                self.assertIn(spec['require'], (0, 1), ctx)
                self.assertIsInstance(spec['choice'], list, ctx)
                self.assertTrue(spec['label'], ctx)
                self.assertIsInstance(spec['default'], (str, int, float, bool), ctx)
                ast_spec = declared[name]
                self.assertEqual(spec['type'], ast_spec['type'],
                                 '%s 类型不一致: patch=%s argparse=%s' % (ctx, spec['type'], ast_spec['type']))
                self.assertEqual(spec['default'], ast_spec['default'],
                                 '%s 默认值不一致: patch=%r argparse=%r' % (ctx, spec['default'], ast_spec['default']))
                self.assertEqual(spec['require'], 1 if ast_spec['required'] else 0,
                                 '%s 必填标记不一致' % ctx)

    def test_image_name_matches_buildsh_and_tag_date(self):
        for key, entry in self.patch.items():
            dir_name = entry['gitpath'].split('/job-template/job/')[-1]
            buildsh_path = os.path.join(JOB_DIR, dir_name, 'build.sh')
            image, text = build_image_from_buildsh(buildsh_path)
            self.assertIn('docker build --network=host', text, '%s build.sh 缺 --network=host' % key)
            self.assertEqual(entry['image_name'], image,
                             '%s 种子镜像 %s 与 build.sh 产物 %s 不一致' % (key, entry['image_name'], image))
            self.assertTrue(image.endswith(':%s' % IMAGE_TAG),
                            '%s 镜像 tag 应为统一日期 %s: %s' % (key, IMAGE_TAG, image))
            self.assertEqual(image, 'ccr.ccs.tencentyun.com/cube-studio/%s:%s' % (dir_name, IMAGE_TAG), key)

    def test_dockerfile_copies_operator_and_pkgs(self):
        for key, entry in self.patch.items():
            dir_name = entry['gitpath'].split('/job-template/job/')[-1]
            with open(os.path.join(JOB_DIR, dir_name, 'Dockerfile'), encoding='utf-8') as f:
                dockerfile = f.read()
            self.assertIn('COPY job/%s/ /app/' % dir_name, dockerfile, key)
            self.assertIn('COPY job/pkgs /app/job/pkgs', dockerfile, key)
            self.assertIn('stern', dockerfile, key)
            self.assertIn('kubernetes', dockerfile, key)

    def test_readme_documents_upstream_license_and_build(self):
        for key, entry in self.patch.items():
            dir_name = entry['gitpath'].split('/job-template/job/')[-1]
            with open(os.path.join(JOB_DIR, dir_name, 'README.md'), encoding='utf-8') as f:
                readme = f.read()
            self.assertIn('许可证', readme, key)
            self.assertIn('镜像需先执行 build.sh 构建推仓', readme, key)
            for arg_name in flatten_args(entry):
                self.assertIn('`%s`' % arg_name, readme, '%s README 参数表缺 %s' % (key, arg_name))


if __name__ == '__main__':
    unittest.main()
