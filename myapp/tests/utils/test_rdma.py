"""R2 RDMA 单 pod 下发：单任务 debug/run 与 notebook 的 pod 构建走与 launcher 同语义的 env + 扩展资源。

语义（对齐 job-template launcher 与 view_pipeline 既有契约）：
- 申请数非 0 → 容器 env 恒下发 KFJ_TASK_RESOURCE_RDMA / RDMA_RESOURCE_NAME；
- pod 自身申请扩展资源仅在 RDMA_RESOURCE_NAME 已配置时；未配置记 WARNING（不静默）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_rdma.py'
"""
import ast
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, conf
from myapp.exceptions import MyappException
from myapp.utils import core
from myapp.utils.py.py_k8s import K8s
from myapp.utils.rdma import parse_rdma_count, rdma_env_items, rdma_resource_requests

REPO = Path(__file__).resolve().parents[3]
RDMA_NAME = 'rdma/rdma_shared_device_a'


class TestRdmaContract(unittest.TestCase):

    def test_parse_empty_and_zero(self):
        for value in ('', '0', None, '  '):
            self.assertEqual(parse_rdma_count(value), 0)
        self.assertEqual(parse_rdma_count('2'), 2)

    def test_parse_rejects_invalid(self):
        for bad in ('abc', '-1', '1.5'):
            with self.assertRaises(MyappException):
                parse_rdma_count(bad)

    def test_env_items_when_requested(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': RDMA_NAME}):
            self.assertEqual(rdma_env_items('2'), [
                ('KFJ_TASK_RESOURCE_RDMA', '2'),
                ('RDMA_RESOURCE_NAME', RDMA_NAME),
            ])

    def test_env_items_empty_when_not_requested(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': RDMA_NAME}):
            self.assertEqual(rdma_env_items('0'), [])

    def test_env_items_still_injected_when_name_unconfigured(self):
        # pipeline 既有契约（test_pipeline_gpu_env.test_rdma_env_when_config_empty）：env 照发，资源名为空串
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': ''}):
            self.assertEqual(rdma_env_items('1'), [
                ('KFJ_TASK_RESOURCE_RDMA', '1'),
                ('RDMA_RESOURCE_NAME', ''),
            ])

    def test_requests_when_configured(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': RDMA_NAME}):
            self.assertEqual(rdma_resource_requests('2'), {RDMA_NAME: 2})

    def test_requests_empty_when_not_requested(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': ''}):
            self.assertEqual(rdma_resource_requests('0'), {})

    def test_requests_skip_and_warn_when_name_unconfigured(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': ''}):
            with self.assertLogs('myapp.utils.rdma', level='WARNING') as logs:
                self.assertEqual(rdma_resource_requests('1'), {})
        self.assertIn('RDMA_RESOURCE_NAME', logs.output[0])


class TestMakeContainerRdma(unittest.TestCase):

    @staticmethod
    def _container(resource_rdma):
        k8s = object.__new__(K8s)
        k8s.get_gpu = core.get_gpu
        k8s.get_volume_mounts = lambda volume_mount, username: ([], [])
        return k8s.make_container(
            name='t', command=['x'], args=None, volume_mount='', working_dir='',
            resource_memory='1G', resource_cpu='1', resource_gpu='0',
            image_pull_policy='Always', image='img', env={}, privileged=False,
            username='u', resource_rdma=resource_rdma)

    def test_requests_and_limits_carry_rdma_resource(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': RDMA_NAME}):
            container = self._container('2')
        self.assertEqual(container.resources.requests[RDMA_NAME], '2')
        self.assertEqual(container.resources.limits[RDMA_NAME], '2')

    def test_no_rdma_request_keeps_resources_unchanged(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': RDMA_NAME}):
            container = self._container('')
        self.assertNotIn(RDMA_NAME, container.resources.requests)
        self.assertNotIn(RDMA_NAME, container.resources.limits)

    def test_unconfigured_name_skips_resource_with_warning(self):
        with mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': ''}):
            with self.assertLogs('myapp.utils.rdma', level='WARNING'):
                container = self._container('1')
        self.assertNotIn(RDMA_NAME, container.resources.requests)


class TestRunPodRdma(unittest.TestCase):

    def test_single_task_debug_pod_gets_rdma_env_and_resource(self):
        from myapp.views.view_task import Task_ModelView_Base

        job_template = mock.Mock()
        job_template.env = ''
        job_template.expand = '{}'
        job_template.images = mock.Mock()
        job_template.images.repository.hubsecret = 'hub'
        job_template.host_aliases = ''
        job_template.privileged = False
        job_template.accounts = ''
        job_template.get_env = lambda key: ''
        task = mock.Mock()
        task.id = 7
        task.name = 'tsk'
        task.volume_mount = ''
        task.resource_cpu = '1'
        task.resource_memory = '1G'
        task.resource_gpu = '0'
        task.resource_rdma = '2'
        task.job_template = job_template
        task.get_node_selector = lambda: 'cpu=true;org=public'
        task.pipeline.id = 3
        task.pipeline.name = 'pipe'
        task.pipeline.global_env = ''
        task.pipeline.created_by.username = 'alice'
        task.pipeline.project.name = 'proj'
        task.pipeline.project.cluster = {'NAME': 'dev'}

        k8s_client = mock.Mock()
        fake_db = mock.Mock()
        fake_db.session.query.return_value.filter.return_value.all.return_value = []
        conf_patch = dict(conf)
        conf_patch.update({'RDMA_RESOURCE_NAME': RDMA_NAME, 'GLOBAL_ENV': {}, 'HOSTALIASES': '',
                           'HUBSECRET': [], 'IMAGE_PULL_POLICY': 'Always', 'BLACK_PORT': [10250]})
        with app.test_request_context():
            from flask import g
            g.user = SimpleNamespace(username='alice', id=1, is_admin=lambda: False)
            with mock.patch('myapp.views.view_task.db', fake_db), \
                 mock.patch('myapp.views.view_task.conf', conf_patch), \
                 mock.patch.dict(conf, {'RDMA_RESOURCE_NAME': RDMA_NAME}):
                Task_ModelView_Base.run_pod(
                    mock.Mock(), task, k8s_client, 'run-1', 'pipeline', 'pod-1', 'img:latest',
                    '/mnt', None, None)

        kwargs = k8s_client.create_debug_pod.call_args.kwargs
        self.assertIn('KFJ_TASK_RESOURCE_RDMA=2', kwargs['env'])
        self.assertIn('RDMA_RESOURCE_NAME=%s' % RDMA_NAME, kwargs['env'])
        self.assertEqual(kwargs['resource_rdma'], '2')


class TestNotebookAndTaskWiring(unittest.TestCase):
    """接线契约（静态）：单任务/Notebook 的 pod 创建必须传 resource_rdma，防止后续编辑漏接线。"""

    def _assert_calls_pass_rdma(self, rel_path, func_names):
        tree = ast.parse((REPO / rel_path).read_text(encoding='utf-8'))
        calls = [node for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                 and node.func.attr in func_names]
        self.assertTrue(calls, '%s 中未找到 %s 调用' % (rel_path, func_names))
        for call in calls:
            keywords = {kw.arg for kw in call.keywords}
            self.assertIn('resource_rdma', keywords,
                          '%s:%d 调用 %s 未传 resource_rdma' % (rel_path, call.lineno, call.func.attr))

    def test_record_pod_creators_pass_resource_rdma(self):
        self._assert_calls_pass_rdma('myapp/views/view_notebook.py', ('make_pod', 'create_debug_pod'))
        self._assert_calls_pass_rdma('myapp/views/view_task.py', ('create_debug_pod',))


if __name__ == '__main__':
    unittest.main()
