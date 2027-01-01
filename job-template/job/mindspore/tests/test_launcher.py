# -*- coding: utf-8 -*-
"""mindspore 算子单测：argparse ↔ 种子补丁对齐、Volcano Job 纯函数构造。"""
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

spec = importlib.util.spec_from_file_location('mindspore_launcher', os.path.join(OP_DIR, 'launcher.py'))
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


class MindsporeLauncherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)['mindspore']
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

    def test_build_job_volcano(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--image', 'custom-ms', '--working_dir', '/mnt/x',
                                    '--command', 'msrun train.py', '--num_worker', '4'])
        body = launcher.build_job(args, ctx, 'msjob-train-demo-abcd')
        self.assertEqual(body['apiVersion'], 'batch.volcano.sh/v1alpha1')
        self.assertEqual(body['kind'], 'Job')
        self.assertEqual(body['metadata']['name'], 'msjob-train-demo-abcd')
        spec = body['spec']
        self.assertEqual(spec['schedulerName'], 'volcano')
        self.assertEqual(spec['minAvailable'], 4)
        self.assertEqual(spec['queue'], 'default')
        self.assertEqual(len(spec['tasks']), 1)
        task = spec['tasks'][0]
        self.assertEqual(task['name'], 'worker')
        self.assertEqual(task['replicas'], 4)
        container = task['template']['spec']['containers'][0]
        self.assertEqual(container['image'], 'custom-ms')
        self.assertEqual(container['workingDir'], '/mnt/x')
        self.assertEqual(container['command'], ['bash', '-c', 'msrun train.py'])
        self.assertEqual(container['resources']['limits']['nvidia.com/gpu'], 2)
        env = {item['name']: item['value'] for item in container['env']}
        self.assertEqual(env['NCCL_DEBUG'], 'INFO')
        self.assertEqual(env['GPU_NUM'], '2')
        self.assertEqual(env['VC_TASK_ROLE'], 'worker')

    def test_no_gpu_and_rdma_resources(self):
        env = dict(ENV, KFJ_TASK_RESOURCE_GPU='0', KFJ_TASK_RESOURCE_RDMA='1',
                   RDMA_RESOURCE_NAME='rdma/ib')
        ctx = launcher.load_context(env)
        args = launcher.parse_args(['--working_dir', '/mnt/', '--command', 'python3 mnist.py'])
        body = launcher.build_job(args, ctx, 'msjob-refused-pods')
        container = body['spec']['tasks'][0]['template']['spec']['containers'][0]
        env_map = {item['name']: item['value'] for item in container['env']}
        self.assertEqual(env_map['NVIDIA_VISIBLE_DEVICES'], 'none')
        self.assertEqual(container['resources']['limits']['rdma/ib'], 1)
        self.assertEqual(container['securityContext']['capabilities']['add'], ['IPC_LOCK'])

    def test_rejects_nonpositive_workers(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--working_dir', '/mnt/', '--command', 'python3 mnist.py',
                                    '--num_worker', '0'])
        with self.assertRaises(ValueError):
            launcher.build_job(args, ctx, 'msjob-zero')


if __name__ == '__main__':
    unittest.main()
