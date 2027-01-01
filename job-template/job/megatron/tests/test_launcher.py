# -*- coding: utf-8 -*-
"""megatron 算子单测：--cluster 多角色解析与 Volcano Job 构造。"""
import ast
import importlib.util
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
OP_DIR = os.path.dirname(HERE)
JOB_TEMPLATE_DIR = os.path.abspath(os.path.join(OP_DIR, '..', '..'))
REPO = os.path.dirname(JOB_TEMPLATE_DIR)
PATCH_PATH = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-f1a.json')
for path in (OP_DIR, JOB_TEMPLATE_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

spec = importlib.util.spec_from_file_location('megatron_launcher', os.path.join(OP_DIR, 'launcher.py'))
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

ENV = {
    'KFJ_NAMESPACE': 'ns', 'KFJ_PIPELINE_ID': '10', 'KFJ_TASK_ID': '20',
    'KFJ_TASK_NAME': 'task', 'KFJ_PIPELINE_NAME': 'train_demo', 'KFJ_RUN_ID': 'run-1',
    'KFJ_CREATOR': 'alice', 'KFJ_RUNNER': 'alice', 'KFJ_TASK_PROJECT_NAME': 'public',
    'KFJ_TASK_IMAGES': 'fallback-image', 'KFJ_TASK_RESOURCE_CPU': '4',
    'KFJ_TASK_RESOURCE_MEMORY': '16G', 'KFJ_TASK_RESOURCE_GPU': '2',
    'GPU_RESOURCE_NAME': 'nvidia.com/gpu', 'KFJ_TASK_NODE_SELECTOR': 'cpu=true,train=true',
    'HUBSECRET': 'hubsecret', 'IMAGE_PULL_POLICY': 'IfNotPresent',
}


class MegatronLauncherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)['megatron']
        cls.schema = cls.patch['job_template_args']['分布式训练']

    def test_argparse_matches_patch(self):
        with open(os.path.join(OP_DIR, 'launcher.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        declared = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == 'add_argument':
                name = node.args[0].value
                kw = {k.arg: k.value for k in node.keywords if k.arg}
                declared[name] = {
                    'type': kw['type'].id if 'type' in kw else 'str',
                    'default': (ast.literal_eval(kw['default'])
                                if isinstance(kw['default'], ast.Constant)
                                else getattr(launcher, kw['default'].id))
                    if 'default' in kw else None,
                    'required': ast.literal_eval(kw['required']) if 'required' in kw else False,
                }
        self.assertEqual(set(declared), set(self.schema))
        for name, item in self.schema.items():
            self.assertEqual(item['type'], declared[name]['type'], name)
            self.assertEqual(item['default'], declared[name]['default'], name)
            self.assertEqual(item['require'], 1 if declared[name]['required'] else 0, name)

    def test_default_image_matches_patch(self):
        self.assertEqual(launcher.DEFAULT_IMAGE, self.patch['image_name'])

    def test_parse_cluster_spec(self):
        self.assertEqual(launcher.parse_cluster_spec('master=1\nworker=3'),
                         [('master', 1), ('worker', 3)])
        self.assertEqual(launcher.parse_cluster_spec('worker:2'), [('worker', 2)])
        for bad in ('', 'worker', 'worker=x', 'worker=0', '=2'):
            with self.assertRaises(ValueError):
                launcher.parse_cluster_spec(bad)

    def test_build_job_multi_role(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--image', 'custom-meg', '--working_dir', '/mnt/x',
                                    '--command', 'bash start.sh', '--cluster', 'master=1\nworker=3'])
        body = launcher.build_job(args, ctx, 'megatron-train-demo-abcd')
        self.assertEqual(body['kind'], 'Job')
        self.assertEqual(body['spec']['minAvailable'], 4)
        tasks = {task['name']: task for task in body['spec']['tasks']}
        self.assertEqual(set(tasks), {'master', 'worker'})
        self.assertEqual(tasks['master']['replicas'], 1)
        self.assertEqual(tasks['worker']['replicas'], 3)
        for role, task in tasks.items():
            container = task['template']['spec']['containers'][0]
            self.assertEqual(container['image'], 'custom-meg')
            self.assertEqual(container['command'], ['bash', '-c', 'bash start.sh'])
            env = {item['name']: item['value'] for item in container['env']}
            self.assertEqual(env['VC_TASK_ROLE'], role)
            self.assertEqual(container['resources']['limits']['nvidia.com/gpu'], 2)

    def test_default_cluster_single_worker(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--working_dir', '/mnt/', '--command', 'python3 mnist.py'])
        body = launcher.build_job(args, ctx, 'megatron-default')
        self.assertEqual(body['spec']['tasks'][0]['name'], 'worker')
        self.assertEqual(body['spec']['tasks'][0]['replicas'], 3)


if __name__ == '__main__':
    unittest.main()
