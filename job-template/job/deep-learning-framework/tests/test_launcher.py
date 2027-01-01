# -*- coding: utf-8 -*-
"""mindformers（deep-learning-framework）算子单测：PyTorchJob 构造与参数追加。"""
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

SCRIPT = os.path.join(OP_DIR, 'launcher-mindformers.py')
spec = importlib.util.spec_from_file_location('mindformers_launcher', SCRIPT)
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


class MindformersLauncherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)['mindformers']
        cls.schema = cls.patch['job_template_args']['分布式训练']

    def test_argparse_matches_patch(self):
        with open(SCRIPT, encoding='utf-8') as f:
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

    def test_build_job_pytorchjob_master_worker(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--working_dir', '/mnt/x', '--command', 'python3 run.py',
                                    '--num_worker', '3'])
        body = launcher.build_job(args, ctx, 'mindjob-train-demo-abcd')
        self.assertEqual(body['apiVersion'], 'kubeflow.org/v1')
        self.assertEqual(body['kind'], 'PyTorchJob')
        specs = body['spec']['pytorchReplicaSpecs']
        self.assertEqual(set(specs), {'Master', 'Worker'})
        self.assertEqual(specs['Master']['replicas'], 1)
        self.assertEqual(specs['Worker']['replicas'], 2)
        self.assertEqual(body['spec']['backoffLimit'], 3)
        master_cmd = specs['Master']['template']['spec']['containers'][0]['command'][-1]
        worker_cmd = specs['Worker']['template']['spec']['containers'][0]['command'][-1]
        for cmd in (master_cmd, worker_cmd):
            self.assertTrue(cmd.startswith('python3 run.py 3 '), cmd)
            self.assertIn('MASTER_ADDR', cmd)
            self.assertIn('MASTER_PORT', cmd)
            self.assertIn('RANK', cmd)

    def test_single_worker_only_master(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--working_dir', '/mnt/', '--command', 'python3 run.py',
                                    '--num_worker', '1'])
        body = launcher.build_job(args, ctx, 'mindjob-single')
        self.assertEqual(set(body['spec']['pytorchReplicaSpecs']), {'Master'})

    def test_command_append_helper(self):
        cmd = launcher.build_mindformers_command('python3 train.py', 2)
        self.assertTrue(cmd.startswith('python3 train.py 2 '))
        self.assertIn('${MASTER_ADDR}', cmd)
        self.assertIn('${MASTER_PORT:-23456}', cmd)
        self.assertIn('${RANK:-0}', cmd)

    def test_rejects_zero_workers(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--working_dir', '/mnt/', '--command', 'python3 run.py',
                                    '--num_worker', '0'])
        with self.assertRaises(ValueError):
            launcher.build_job(args, ctx, 'mindjob-zero')


if __name__ == '__main__':
    unittest.main()
