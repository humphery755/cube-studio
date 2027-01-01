# -*- coding: utf-8 -*-
"""mpi 算子单测：MPIJob 构造（Launcher mpirun + Worker sleep）。"""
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

spec = importlib.util.spec_from_file_location('mpi_launcher', os.path.join(OP_DIR, 'launcher.py'))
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


class MpiLauncherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)['mpi']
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
        self.assertIn('--work_images', declared)
        for name, item in self.schema.items():
            self.assertEqual(item['type'], declared[name]['type'], name)
            self.assertEqual(item['default'], declared[name]['default'], name)
            self.assertEqual(item['require'], 1 if declared[name]['required'] else 0, name)

    def test_default_image_matches_patch(self):
        self.assertEqual(launcher.DEFAULT_IMAGE, self.patch['image_name'])

    def test_build_mpirun_args(self):
        from job.pkgs.distributed_launcher import build_mpirun_args
        args = build_mpirun_args(4, 'python3 train.py --lr 0.1')
        self.assertEqual(args[:2], ['-np', '4'])
        self.assertIn('--allow-run-as-root', args)
        self.assertEqual(args[-4:], ['python3', 'train.py', '--lr', '0.1'])
        with self.assertRaises(ValueError):
            build_mpirun_args(0, 'python3 train.py')

    def test_build_job_mpijob(self):
        ctx = launcher.load_context(ENV)
        args = launcher.parse_args(['--working_dir', '/mnt/admin',
                                    '--command', 'python3 tensorflow2_mnist.py',
                                    '--num_worker', '3'])
        body = launcher.build_job(args, ctx, 'mpijob-train-demo-abcd')
        self.assertEqual(body['apiVersion'], 'kubeflow.org/v1')
        self.assertEqual(body['kind'], 'MPIJob')
        self.assertEqual(body['spec']['slotsPerWorker'], 1)
        self.assertEqual(body['spec']['cleanPodPolicy'], 'Running')
        specs = body['spec']['mpiReplicaSpecs']
        self.assertEqual(specs['Launcher']['replicas'], 1)
        self.assertEqual(specs['Worker']['replicas'], 3)
        launcher_container = specs['Launcher']['template']['spec']['containers'][0]
        self.assertEqual(launcher_container['name'], 'mpi-launcher')
        self.assertEqual(launcher_container['command'][0], 'mpirun')
        self.assertIn('-np', launcher_container['command'])
        self.assertEqual(launcher_container['command'][-2:], ['python3', 'tensorflow2_mnist.py'])
        self.assertEqual(launcher_container['image'], launcher.DEFAULT_IMAGE)
        self.assertNotIn('nvidia.com/gpu', launcher_container['resources']['limits'])
        worker = specs['Worker']['template']
        worker_container = worker['spec']['containers'][0]
        self.assertEqual(worker_container['name'], 'mpi-worker')
        self.assertEqual(worker_container['command'], ['bash', '-c', 'sleep infinity'])
        self.assertEqual(worker_container['resources']['limits']['nvidia.com/gpu'], 2)
        self.assertEqual(worker['metadata']['labels']['mpi-role'], 'Worker')
        self.assertEqual(specs['Launcher']['template']['metadata']['labels']['mpi-role'], 'Launcher')


if __name__ == '__main__':
    unittest.main()
