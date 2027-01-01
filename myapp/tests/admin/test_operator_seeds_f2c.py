"""WP-F2c 推荐模型算子种子契约测试（9 目录，无需 DB / 不导入 torch）。

断言：
- 补丁 docs/superpowers/plans/patches/2027-01-01-f2c.json 的键均在原种子中存在；
- gitpath 指向仓内真实目录，命令入口文件存在且与 --model_name 一致；
- AST 解析 launcher.py 的 argparse 参数集合 == 补丁 args 全集；
- 无「商业版/企业版」与 enterprise 标记，force_update 为真；
- build.sh 产物 tag 与种子 image_name 一致（20270101）；
- Dockerfile 包含 torch-rechub 上游库并复制公共运行时；
- 参数 schema 形状合法（type/choice/default/require/label）。

运行：.venv/bin/python myapp/tests/admin/test_operator_seeds_f2c.py
"""
import ast
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
SEEDS_PATH = os.path.join(REPO, 'myapp', 'init', 'init-job-template.json')
PATCH_PATH = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f2c.json')
JOB_DIR = os.path.join(REPO, 'job-template', 'job')

TARGET_DIRS = ['din', 'comirec', 'mind', 'mmoe', 'ple', 'esmm', 'dtower', 'deepfm', 'youtube']
EXPECTED_IMAGE_PREFIX = 'ccr.ccs.tencentyun.com/cube-studio'
EXPECTED_TAG = '20270101'
ALLOWED_TYPES = {'int', 'bool', 'str', 'text', 'enum', 'float', 'multiple', 'dict', 'list', 'file', 'json'}
CORE_ARGS = {'--mode', '--model_name', '--dataset_path', '--output_dir', '--epochs',
             '--batch_size', '--learning_rate', '--embedding_dim', '--hidden_dims'}


def declared_options(path):
    with open(path, encoding='utf-8') as handle:
        tree = ast.parse(handle.read(), filename=path)
    options = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'add_argument'
                and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and node.args[0].value.startswith('--')):
            options.add(node.args[0].value)
    return options


def flatten_args(entry):
    args = {}
    for group, group_args in (entry.get('job_template_args') or {}).items():
        args.update(group_args)
    return args


def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def docker_image_from_buildsh(path):
    text = read_text(path)
    match = re.search(r'docker build[^\n]*\s-t\s+([^\s\\]+)', text)
    if not match:
        return None
    image = match.group(1).strip('"\'')
    return re.sub(r'^\$\{?hubhost\}?', EXPECTED_IMAGE_PREFIX, image)


class OperatorSeedsF2cTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SEEDS_PATH, encoding='utf-8') as f:
            cls.seeds = json.load(f)
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)

    def test_patch_keys_exist_in_seed_and_cover_targets(self):
        self.assertEqual(set(self.patch), set(TARGET_DIRS))
        for key in self.patch:
            self.assertIn(key, self.seeds, '补丁键 %s 不在原种子 init-job-template.json 中' % key)

    def test_gitpath_directory_command_and_force_update(self):
        for key, entry in self.patch.items():
            with self.subTest(key=key):
                self.assertTrue(entry.get('force_update'), '%s 缺 force_update=true' % key)
                self.assertEqual(entry['gitpath'], '/job-template/job/%s' % key)
                dir_path = os.path.join(REPO, entry['gitpath'].lstrip('/'))
                self.assertTrue(os.path.isdir(dir_path), '%s gitpath 目录不存在: %s' % (key, entry['gitpath']))
                command = entry['job_template_command']
                self.assertIn('launcher.py', command, '%s command 未调用 launcher.py: %r' % (key, command))
                self.assertIn('--model_name %s' % key, command, '%s command 未固化 --model_name' % key)
                self.assertTrue(os.path.isfile(os.path.join(dir_path, 'launcher.py')),
                                '%s 缺 launcher.py' % key)
                for required_file in ('spec.py', 'Dockerfile', 'build.sh', 'README.md'):
                    self.assertTrue(os.path.isfile(os.path.join(dir_path, required_file)),
                                    '%s 缺 %s' % (key, required_file))
                self.assertTrue(os.path.isdir(os.path.join(dir_path, 'tests')),
                                '%s 缺 tests/' % key)
                self.assertEqual(entry['job_template_expand'].get('help_url'),
                                 '/job-template/job/%s' % key)

    def test_argparse_args_equal_patch_args(self):
        for key, entry in self.patch.items():
            with self.subTest(key=key):
                launcher_path = os.path.join(REPO, 'job-template', 'job', key, 'launcher.py')
                declared = declared_options(launcher_path)
                patched = set(flatten_args(entry))
                self.assertTrue(patched, '%s 补丁 args 为空' % key)
                self.assertEqual(declared, patched,
                                 '%s launcher argparse 与补丁 args 不一致: 仅代码=%s 仅补丁=%s'
                                 % (key, sorted(declared - patched), sorted(patched - declared)))
                self.assertTrue(CORE_ARGS <= declared,
                                '%s 缺通用参数: %s' % (key, sorted(CORE_ARGS - declared)))

    def test_no_commercial_or_enterprise_marks(self):
        for key, entry in self.patch.items():
            with self.subTest(key=key):
                describe = entry['job_template_describe']
                self.assertNotIn('商业版', describe, key)
                self.assertNotIn('企业版', describe, key)
                self.assertNotIn('enterprise', json.dumps(entry['job_template_expand'], ensure_ascii=False), key)
                self.assertIn('torch-rechub', describe, '%s describe 未注明上游实现' % key)

    def test_image_name_matches_buildsh_tag(self):
        for key, entry in self.patch.items():
            with self.subTest(key=key):
                buildsh = os.path.join(JOB_DIR, key, 'build.sh')
                image = docker_image_from_buildsh(buildsh)
                self.assertIsNotNone(image, '%s build.sh 未找到 docker build -t' % key)
                self.assertEqual(entry['image_name'], image,
                                 '%s 种子镜像 %s 与 build.sh 产物 %s 不一致' % (key, entry['image_name'], image))
                expected = '%s/%s:%s' % (EXPECTED_IMAGE_PREFIX, key, EXPECTED_TAG)
                self.assertEqual(entry['image_name'], expected)
                build_text = read_text(buildsh)
                self.assertIn('hubhost=${HUBHOST:-%s}' % EXPECTED_IMAGE_PREFIX, build_text)
                self.assertIn('docker build --network=host', build_text)

    def test_seed_entry_metadata(self):
        for key, entry in self.patch.items():
            with self.subTest(key=key):
                original = self.seeds[key]
                self.assertEqual(entry['job_template_name'], key)
                self.assertEqual(entry['project_name'], original['project_name'],
                                 '%s project_name 分组被改变' % key)
                self.assertEqual(entry['job_template_expand'].get('index'),
                                 original['job_template_expand'].get('index'))

    def test_arg_schema_shapes(self):
        for key, entry in self.patch.items():
            for group, group_args in entry['job_template_args'].items():
                for arg_name, spec in group_args.items():
                    ctx = '%s/%s/%s' % (key, group, arg_name)
                    self.assertIn(spec['type'], ALLOWED_TYPES, ctx)
                    self.assertIsInstance(spec['label'], str, ctx)
                    self.assertTrue(spec['label'], ctx)
                    self.assertIn(spec['require'], (0, 1), '%s require=%r' % (ctx, spec['require']))
                    self.assertIsInstance(spec['choice'], list, '%s choice=%r' % (ctx, spec['choice']))
                    self.assertIsInstance(spec['default'], (str, int, float, bool), '%s default=%r' % (ctx, spec['default']))
                    if spec['type'] == 'enum':
                        self.assertTrue(spec['choice'], ctx)
                        self.assertIn(spec['default'], spec['choice'], ctx)
                    else:
                        self.assertEqual(spec['choice'], [], ctx)
                    if spec['type'] == 'bool':
                        self.assertIsInstance(spec['default'], bool, ctx)
                    if spec['type'] == 'int':
                        self.assertIsInstance(spec['default'], int, ctx)
                    if spec['type'] == 'float':
                        self.assertIsInstance(spec['default'], float, ctx)

    def test_dockerfile_uses_torch_rechub_and_shared_runtime(self):
        for key in TARGET_DIRS:
            with self.subTest(key=key):
                text = read_text(os.path.join(JOB_DIR, key, 'Dockerfile'))
                self.assertIn('torch-rechub==1.1.0', text)
                self.assertIn('COPY job/rec_common/ /app/rec_common/', text)
                self.assertIn('COPY job/%s/ /app/%s/' % (key, key), text)
                readme = read_text(os.path.join(JOB_DIR, key, 'README.md'))
                self.assertIn('torch-rechub', readme)
                self.assertIn('MIT', readme)

    def test_shared_runtime_exists(self):
        for name in ('__init__.py', 'args_utils.py', 'io_utils.py', 'tabular.py',
                     'ctr.py', 'matching.py', 'runner.py', 'dataset_utils.py', 'sample_utils.py'):
            self.assertTrue(os.path.isfile(os.path.join(JOB_DIR, 'rec_common', name)),
                            '缺公共运行时 rec_common/%s' % name)


if __name__ == '__main__':
    unittest.main()
