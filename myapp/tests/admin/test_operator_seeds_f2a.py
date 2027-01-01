# -*- coding: utf-8 -*-
"""WP-F2a 种子补丁契约测试：CV/语音/NLP 7 个算子目录 + 9 条模板。

断言：
- 补丁键必须在原种子 init-job-template.json 中存在；
- gitpath 目录存在、job_template_command 指向的运行文件存在；
- 入口脚本 argparse 声明的参数集合 == 补丁 job_template_args 参数全集（多命令模板逐命令）；
- job_template_describe 无「商业版/企业版」，expand 无 enterprise；
- force_update 为真；
- image_name 与 build.sh 产物名一致（解析 HUBHOST 默认值）；
- 每个目录含 Dockerfile / build.sh / README.md / tests。

运行：.venv/bin/python myapp/tests/admin/test_operator_seeds_f2a.py
"""
import ast
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, '..', '..', '..')
SEEDS_PATH = os.path.join(REPO, 'myapp', 'init', 'init-job-template.json')
PATCH_PATH = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f2a.json')
JOB_DIR = os.path.join(REPO, 'job-template', 'job')

# 模板 → (目录, 入口脚本, 参数个数) —— 与设计 §5.7 F2a 一致
TEMPLATE_SPEC = {
    'yolo26': ('yolo26', 'train.py', 9),
    'paddleocr': ('paddleocr-train', 'train.py', 17),
    'vit': ('vit-train', 'train.py', 13),
    'swinb': ('swinb-train', 'train.py', 16),
    'structbert': ('structbert-train', 'train.py', 14),
    'audio-augment': ('voice-process', 'augment-audio-dataset.py', 4),
    'audio-clean': ('voice-process', 'clean-audio-dataset.py', 11),
    'audio-quality-assessment': ('voice-process', 'audio-dataset-eval.py', 5),
    'paddlespeech': ('paddlespeech-train', 'train.py', 13),
}
ALLOWED_TYPES = {'int', 'bool', 'str', 'text', 'enum', 'float', 'multiple', 'dict', 'list', 'file', 'json'}


def flatten_args(entry):
    flat = {}
    for _group, group_args in (entry.get('job_template_args') or {}).items():
        flat.update(group_args)
    return flat


def script_argparse_params(script_path):
    """AST 解析脚本中 argparse `add_argument('--xxx', ...)` 声明的全部参数名。"""
    with open(script_path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), filename=script_path)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) \
                    and first.value.startswith('--'):
                names.add(first.value.split('=', 1)[0])
    return names


def buildsh_image(path):
    """解析 build.sh：HUBHOST 默认值 + docker build -t 目标，展开为完整镜像名。"""
    with open(path, encoding='utf-8') as f:
        text = f.read()
    m_host = re.search(r'hubhost\s*=\s*\$\{HUBHOST:-([^}]+)\}', text)
    hubhost = m_host.group(1).strip() if m_host else 'ccr.ccs.tencentyun.com/cube-studio'
    m_build = re.search(r'docker build[^\n]*?\s-t\s+([^\s\\]+)', text)
    if not m_build:
        return None
    image = m_build.group(1).strip('"\'')
    image = image.replace('${hubhost}', hubhost).replace('$hubhost', hubhost)
    return image


class OperatorSeedsF2aTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SEEDS_PATH, encoding='utf-8') as f:
            cls.seeds = json.load(f)
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)

    def test_patch_keys_exist_in_original_seeds(self):
        self.assertEqual(set(self.patch), set(TEMPLATE_SPEC))
        for key in self.patch:
            self.assertIn(key, self.seeds, '补丁键 %s 不在原种子中' % key)

    def test_gitpath_and_command_files_exist(self):
        for key, (expected_dir, expected_script, _arg_count) in TEMPLATE_SPEC.items():
            entry = self.patch[key]
            self.assertEqual(entry['gitpath'], '/job-template/job/%s' % expected_dir, key)
            dir_path = os.path.join(REPO, entry['gitpath'].removeprefix('/'))
            self.assertTrue(os.path.isdir(dir_path), '%s gitpath 目录悬空: %s' % (key, entry['gitpath']))
            command = entry['job_template_command']
            self.assertIn(expected_script, command, '%s command=%r 未指向 %s' % (key, command, expected_script))
            self.assertTrue(command.startswith('python '), key)
            self.assertTrue(os.path.isfile(os.path.join(dir_path, expected_script)),
                            '%s 缺运行文件 %s' % (key, expected_script))
            # 三件套 + tests 目录
            for required in ('Dockerfile', 'build.sh', 'README.md'):
                self.assertTrue(os.path.isfile(os.path.join(dir_path, required)),
                                '%s 缺 %s' % (expected_dir, required))
            self.assertTrue(os.path.isdir(os.path.join(dir_path, 'tests')),
                            '%s 缺 tests 目录' % expected_dir)

    def test_argparse_equals_patch_args(self):
        for key, (_dir, _script, expected_count) in TEMPLATE_SPEC.items():
            entry = self.patch[key]
            args = flatten_args(entry)
            self.assertEqual(len(args), expected_count, '%s 参数个数不符' % key)
            dir_path = os.path.join(REPO, entry['gitpath'].removeprefix('/'))
            run_file = entry['job_template_command'].split()[-1]
            declared = script_argparse_params(os.path.join(dir_path, run_file))
            self.assertEqual(declared, set(args),
                             '%s 的 argparse 与补丁 args 不一致:\n  argparse-only=%s\n  patch-only=%s'
                             % (key, sorted(declared - set(args)), sorted(set(args) - declared)))

    def test_args_schema_valid(self):
        for key in self.patch:
            entry = self.patch[key]
            for group, group_args in (entry.get('job_template_args') or {}).items():
                self.assertTrue(group_args, key)
                for arg_name, spec in group_args.items():
                    ctx = '%s/%s/%s' % (key, group, arg_name)
                    self.assertTrue(arg_name.startswith('--'), ctx)
                    self.assertIn(spec['type'], ALLOWED_TYPES, ctx)
                    self.assertIsInstance(spec['label'], str, ctx)
                    self.assertTrue(spec['label'], ctx)
                    self.assertIn(spec['require'], (0, 1), ctx)
                    self.assertIsInstance(spec['choice'], list, ctx)
                    self.assertIsInstance(spec['range'], str, ctx)
                    self.assertIsInstance(spec['default'], (str, int, float, bool), ctx)
                    self.assertEqual(spec['editable'], 1, ctx)
                    if spec['type'] == 'enum':
                        self.assertTrue(spec['choice'], ctx)
                        self.assertIn(spec['default'], spec['choice'], ctx)
                    else:
                        self.assertEqual(spec['choice'], [], ctx)
                    if spec['type'] == 'int':
                        self.assertIsInstance(spec['default'], int, ctx)
                    if spec['type'] == 'float':
                        self.assertIsInstance(spec['default'], float, ctx)

    def test_no_commercial_marks_and_force_update(self):
        for key in self.patch:
            entry = self.patch[key]
            self.assertTrue(entry.get('force_update'), '%s 缺 force_update' % key)
            describe = entry['job_template_describe']
            self.assertNotIn('商业版', describe, key)
            self.assertNotIn('企业版', describe, key)
            self.assertNotIn('enterprise', entry.get('job_template_expand') or {}, key)

    def test_image_name_matches_buildsh(self):
        for key, (expected_dir, _script, _count) in TEMPLATE_SPEC.items():
            entry = self.patch[key]
            buildsh = os.path.join(REPO, 'job-template', 'job', expected_dir, 'build.sh')
            with open(buildsh, encoding='utf-8') as f:
                text = f.read()
            self.assertIn('docker build --network=host', text, '%s build.sh 缺少 --network=host' % expected_dir)
            image = buildsh_image(buildsh)
            self.assertIsNotNone(image, '%s build.sh 未解析到镜像名' % expected_dir)
            self.assertEqual(entry['image_name'], image,
                             '%s 种子镜像 %s 与 build.sh 产物 %s 不一致'
                             % (key, entry['image_name'], image))
            self.assertTrue(image.endswith(':20270101'), image)

    def test_workdir_and_project_preserved(self):
        for key in self.patch:
            self.assertEqual(self.patch[key]['project_name'], self.seeds[key]['project_name'], key)
            self.assertEqual(self.patch[key].get('job_template_workdir', ''),
                             self.seeds[key].get('job_template_workdir', ''), key)
        self.assertEqual(self.patch['yolo26']['job_template_workdir'], '/yolo26')
        for key in ('audio-augment', 'audio-clean', 'audio-quality-assessment'):
            self.assertEqual(self.patch[key]['job_template_workdir'], '/app', key)


if __name__ == '__main__':
    unittest.main()
