"""L48-11 TensorBoard 视图测试：/tensorboard_modelview/api start/stop/status（k8s 全 mock）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_tensorboard_view.py'
"""
import os
import sys
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from kubernetes.client.rest import ApiException

from myapp import app, appbuilder, db
from myapp.models.model_job import Workflow
from myapp.models.model_notebook import Notebook
from myapp.models.model_team import Project
from myapp.views.view_tensorboard import Tensorboard_ModelView_Api


class _FakeApps:
    def __init__(self):
        self.deployments = {}
        self.calls = []

    def read_namespaced_deployment(self, name, namespace):
        if name not in self.deployments:
            raise ApiException(status=404, reason='Not Found')
        return self.deployments[name]

    def create_namespaced_deployment(self, namespace, body):
        self.calls.append(('create', body['metadata']['name'], body))
        self.deployments[body['metadata']['name']] = SimpleNamespace(
            status=SimpleNamespace(ready_replicas=1, replicas=1))
        return body

    def replace_namespaced_deployment(self, name, namespace, body):
        self.calls.append(('replace', name, body))
        return body

    def delete_namespaced_deployment(self, name, namespace):
        self.calls.append(('delete', name))
        if name not in self.deployments:
            raise ApiException(status=404, reason='Not Found')
        del self.deployments[name]
        return {}


class _FakeV1:
    def __init__(self):
        self.services = set()
        self.calls = []
        self.api_client = SimpleNamespace()

    def read_namespaced_service(self, name, namespace):
        if name not in self.services:
            raise ApiException(status=404, reason='Not Found')
        return {}

    def create_namespaced_service(self, namespace, body):
        self.calls.append(('create', body['metadata']['name'], body))
        self.services.add(body['metadata']['name'])
        return body

    def replace_namespaced_service(self, name, namespace, body):
        self.calls.append(('replace', name, body))
        return body

    def delete_namespaced_service(self, name, namespace):
        self.calls.append(('delete', name))
        if name not in self.services:
            raise ApiException(status=404, reason='Not Found')
        self.services.discard(name)
        return {}


class _FakeCustom:
    def __init__(self):
        self.objects = set()
        self.calls = []

    def get_namespaced_custom_object(self, **kwargs):
        if (kwargs['plural'], kwargs['name']) not in self.objects:
            raise ApiException(status=404, reason='Not Found')
        return {}

    def create_namespaced_custom_object(self, **kwargs):
        self.calls.append(('create', kwargs['plural'], kwargs['body']['metadata']['name'], kwargs['body']))
        self.objects.add((kwargs['plural'], kwargs['body']['metadata']['name']))
        return kwargs['body']

    def replace_namespaced_custom_object(self, **kwargs):
        self.calls.append(('replace', kwargs['plural'], kwargs['name'], kwargs['body']))
        return kwargs['body']

    def delete_namespaced_custom_object(self, **kwargs):
        self.calls.append(('delete', kwargs['plural'], kwargs['name']))
        if (kwargs['plural'], kwargs['name']) not in self.objects:
            raise ApiException(status=404, reason='Not Found')
        self.objects.discard((kwargs['plural'], kwargs['name']))
        return {}


class _FakeK8s:
    def __init__(self, *args, **kwargs):
        self.AppsV1Api = _FakeApps()
        self.v1 = _FakeV1()
        self.CustomObjectsApi = _FakeCustom()


def _view():
    return next(v for v in appbuilder.baseviews if isinstance(v, Tensorboard_ModelView_Api))


class TestTensorboardView(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        self.admin_username = admin.username if admin else 'admin'
        tag = uuid.uuid4().hex[:8]
        self.project = Project(name='zz-tb-proj-' + tag, describe='tb test', type='org', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.project_id = self.project.id
        self.notebook = Notebook(
            project_id=self.project.id, name='zz-tb-nb-' + tag, namespace='jupyter',
            images='notebook:base', volume_mount='kubeflow-user-workspace(pvc):/mnt', expand='{}',
        )
        if self.admin_id:
            self.notebook.created_by_fk = self.admin_id
        db.session.add(self.notebook)
        db.session.commit()
        self.notebook_id = self.notebook.id
        self.workflow = Workflow(
            name='zz-tb-wf-' + tag, cluster='dev', namespace='pipeline',
            username=self.admin_username, labels='{}', status_more='{}', spec='{}', status='Running',
        )
        db.session.add(self.workflow)
        db.session.commit()
        self.workflow_id = self.workflow.id

    def tearDown(self):
        db.session.rollback()
        db.session.query(Notebook).filter_by(id=self.notebook_id).delete()
        db.session.query(Workflow).filter_by(id=self.workflow_id).delete()
        db.session.query(Project).filter_by(id=self.project_id).delete()
        db.session.commit()

    def _call(self, method, *args, url='/tensorboard_modelview/api', http_method='POST',
              payload=None, username='admin', is_admin=True):
        view = _view()
        with app.test_request_context(url, method=http_method, json=payload or {}):
            g.user = SimpleNamespace(username=username, id='1', get_id=lambda: '1',
                                     is_admin=lambda: is_admin, is_authenticated=True)
            ret = getattr(view, method)(*args)
            if isinstance(ret, tuple):
                response, status = ret
                return (response.get_json() if hasattr(response, 'get_json') else response), status
            return ret, 200

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_start_status_stop_notebook(self, mock_k8s_cls):
        fake = _FakeK8s()
        mock_k8s_cls.return_value = fake
        payload = {'logdir': '/mnt/%s/logs' % self.admin_username}
        data, status = self._call('start', 'notebook', self.notebook_id, payload=payload,
                                  url='/tensorboard_modelview/api/start/notebook/%s' % self.notebook_id)
        self.assertEqual(status, 200, data)
        self.assertEqual(data['status'], 0)
        result = data['result']
        self.assertEqual(result['name'], 'tensorboard-notebook-%s' % self.notebook_id)
        self.assertEqual(result['namespace'], 'jupyter')
        self.assertEqual(result['logdir'], payload['logdir'])
        self.assertIn('tensorboard-notebook-%s.service.local.com' % self.notebook_id, result['url'])
        # Deployment/Service/VirtualService 都已创建
        self.assertEqual(len(fake.AppsV1Api.calls), 1)
        deployment = fake.AppsV1Api.calls[0][2]
        container = deployment['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['command'], ['tensorboard'])
        self.assertIn('--logdir=%s' % payload['logdir'], container['args'])
        self.assertTrue(container['image'].startswith('tensorflow/tensorboard'))
        self.assertEqual(len(fake.v1.calls), 1)
        self.assertEqual(len(fake.CustomObjectsApi.calls), 1)
        # 状态查询
        data, status = self._call('status', 'notebook', self.notebook_id, http_method='GET',
                                  url='/tensorboard_modelview/api/status/notebook/%s' % self.notebook_id)
        self.assertEqual(status, 200)
        self.assertTrue(data['result']['exists'])
        self.assertTrue(data['result']['ready'])
        self.assertIn('service.local.com', data['result']['url'])
        # 停止
        data, status = self._call('stop', 'notebook', self.notebook_id,
                                  url='/tensorboard_modelview/api/stop/notebook/%s' % self.notebook_id)
        self.assertEqual(status, 200)
        self.assertEqual(set(data['result']['deleted']), {'deployment', 'service', 'virtualservice'})
        data, status = self._call('status', 'notebook', self.notebook_id, http_method='GET',
                                  url='/tensorboard_modelview/api/status/notebook/%s' % self.notebook_id)
        self.assertFalse(data['result']['exists'])

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_start_rejects_bad_logdir(self, mock_k8s_cls):
        data, status = self._call('start', 'notebook', self.notebook_id, payload={'logdir': '/etc/passwd'},
                                  url='/tensorboard_modelview/api/start/notebook/%s' % self.notebook_id)
        self.assertEqual(status, 400)
        self.assertEqual(data['status'], -1)
        mock_k8s_cls.assert_not_called()

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_start_workflow_requires_logdir_under_user(self, mock_k8s_cls):
        fake = _FakeK8s()
        mock_k8s_cls.return_value = fake
        payload = {'logdir': '/mnt/%s/wf_logs' % self.admin_username}
        data, status = self._call('start', 'workflow', self.workflow_id, payload=payload,
                                  url='/tensorboard_modelview/api/start/workflow/%s' % self.workflow_id)
        self.assertEqual(status, 200, data)
        self.assertEqual(data['result']['namespace'], 'pipeline')
        self.assertEqual(data['result']['name'], 'tensorboard-workflow-%s' % self.workflow_id)
        data, status = self._call('start', 'workflow', self.workflow_id, payload={},
                                  url='/tensorboard_modelview/api/start/workflow/%s' % self.workflow_id)
        self.assertEqual(status, 400)

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_unauthorized_and_missing(self, mock_k8s_cls):
        data, status = self._call('start', 'notebook', self.notebook_id,
                                  payload={'logdir': '/mnt/%s/logs' % self.admin_username},
                                  username='stranger', is_admin=False,
                                  url='/tensorboard_modelview/api/start/notebook/%s' % self.notebook_id)
        self.assertEqual(status, 403)
        self.assertEqual(data['status'], -1)
        data, status = self._call('start', 'notebook', 999999,
                                  payload={'logdir': '/mnt/%s/logs' % self.admin_username},
                                  url='/tensorboard_modelview/api/start/notebook/999999')
        self.assertEqual(status, 404)
        data, status = self._call('start', 'badtype', self.notebook_id,
                                  url='/tensorboard_modelview/api/start/badtype/%s' % self.notebook_id)
        self.assertEqual(status, 400)
        mock_k8s_cls.assert_not_called()


if __name__ == '__main__':
    unittest.main()
