"""Notebook 环境镜像保存（L48-12）单测：commit 脚本/仓库选择/运行容器定位/commit pod + mixin 端点。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_notebook_image.py'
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

from myapp import app, conf, db
from myapp.models.model_job import Repository
from myapp.models.model_notebook import Notebook
from myapp.models.model_team import Project
from myapp.utils import notebook_image as ni
from myapp.views.notebook_image_mixin import NotebookImageMixin


class _FakeK8s:
    def __init__(self, pod=None):
        self.pod = pod
        self.created_debug_pods = []
        self.kubeconfig = None

    def v1_read_namespaced_pod(self, name, namespace):
        if self.pod is None:
            raise ApiException(status=404, reason='Not Found')
        return self.pod

    @property
    def v1(self):
        return SimpleNamespace(read_namespaced_pod=self.v1_read_namespaced_pod)

    def create_debug_pod(self, **kwargs):
        self.created_debug_pods.append(kwargs)


def _pod(phase='Running', node='node-1', container='nb-1', cid='docker://abc123'):
    status = SimpleNamespace(phase=phase, container_statuses=[
        SimpleNamespace(name=container, container_id=cid),
    ])
    return SimpleNamespace(spec=SimpleNamespace(node_name=node), status=status)


class TestNotebookImageUtil(unittest.TestCase):
    def setUp(self):
        self.cluster = {
            'NAME': 'dev',
            'KUBECONFIG': '',
            'CONTAINER_CLI': 'docker',
            'DOCKER_SOCKET': '/var/run/docker.sock:/var/run/docker.sock',
            'CONTAINERD_SOCKET': '/run/containerd/containerd.sock:/run/containerd/containerd.sock',
        }
        self.project = SimpleNamespace(name='proj-a', notebook_namespace='jupyter', cluster=self.cluster)
        self.notebook = SimpleNamespace(
            id=5, name='nb-1', namespace='jupyter', images='notebook:base',
            project=self.project,
            created_by=SimpleNamespace(username='alice'),
        )

    def test_default_target_image(self):
        with mock.patch.dict(conf, {'NOTEBOOK_TARGET_IMAGES': 'registry.example.com/jupyter-user:{name}'}):
            self.assertEqual(ni.default_target_image(self.notebook),
                             'registry.example.com/jupyter-user:nb-1')
        with mock.patch.dict(conf, {'NOTEBOOK_TARGET_IMAGES': '', 'PUSH_REPOSITORY_ORG': 'reg/cube/'}):
            self.assertEqual(ni.default_target_image(self.notebook), 'reg/cube/jupyter-user:nb-1')

    def test_select_repository(self):
        repo_other = SimpleNamespace(server='other.registry/org', user='u2', password='p2',
                                     created_by=SimpleNamespace(username='bob'))
        repo_shared = SimpleNamespace(server='reg.example.com/team', user='u1', password='p1',
                                      created_by=SimpleNamespace(username='bob'))
        repo_mine = SimpleNamespace(server='reg.example.com/team/cube-studio', user='u0', password='p0',
                                    created_by=SimpleNamespace(username='alice'))
        chosen = ni.select_repository('reg.example.com/team/cube-studio/jupyter-user:nb-1',
                                      [repo_other, repo_shared, repo_mine], username='alice')
        self.assertIs(chosen, repo_mine)
        partial = ni.select_repository('reg.example.com/team/cube-studio/x:1',
                                       [repo_other, repo_shared], username='alice')
        self.assertIs(partial, repo_shared)
        with self.assertRaises(ValueError):
            ni.select_repository('unknown.registry/x:1', [repo_other], username='alice')
        with self.assertRaises(ValueError):
            ni.select_repository('no-slash-image', [repo_other], username='alice')

    def test_build_login_command(self):
        repo = SimpleNamespace(server='reg.example.com/team', user='u', password='p')
        self.assertEqual(ni.build_login_command('docker', repo),
                         'docker login --username u --password p reg.example.com')

    def test_build_commit_script_docker(self):
        script = ni.build_commit_script('docker', 'abc123', 'reg/jupyter-user:nb-1',
                                        source_image='notebook:base',
                                        login_command='docker login --username u --password p reg')
        self.assertIn('docker login', script)
        self.assertIn("docker inspect --format '{{json .Config.Entrypoint}}' notebook:base", script)
        self.assertIn("docker inspect --format '{{json .Config.Cmd}}' notebook:base", script)
        self.assertIn('--change "ENTRYPOINT $ENTRY"', script)
        self.assertIn('--change "CMD $CMD"', script)
        self.assertIn('docker commit "$@" abc123 reg/jupyter-user:nb-1 && docker push reg/jupyter-user:nb-1', script)

    def test_build_commit_script_nerdctl(self):
        script = ni.build_commit_script('nerdctl', 'cid-9', 'reg/img:1')
        self.assertIn('nerdctl --namespace k8s.io commit "$@" cid-9 reg/img:1', script)
        self.assertIn('nerdctl --namespace k8s.io push reg/img:1', script)
        self.assertNotIn('inspect', script)

    def test_find_running_container(self):
        node, cid = ni.find_running_container(_FakeK8s(_pod()), 'jupyter', 'nb-1', 'nb-1')
        self.assertEqual(node, 'node-1')
        self.assertEqual(cid, 'abc123')
        with self.assertRaises(ValueError):
            ni.find_running_container(_FakeK8s(None), 'jupyter', 'nb-1', 'nb-1')
        with self.assertRaises(ValueError):
            ni.find_running_container(_FakeK8s(_pod(phase='Pending')), 'jupyter', 'nb-1', 'nb-1')
        with self.assertRaises(ValueError):
            ni.find_running_container(_FakeK8s(_pod(node='')), 'jupyter', 'nb-1', 'nb-1')
        with self.assertRaises(ValueError):
            ni.find_running_container(_FakeK8s(_pod(container='other')), 'jupyter', 'nb-1', 'nb-1')
        with self.assertRaises(ValueError):
            ni.find_running_container(_FakeK8s(_pod(cid='')), 'jupyter', 'nb-1', 'nb-1')

    def test_save_notebook_image_docker(self):
        k8s = _FakeK8s(_pod())
        repo = SimpleNamespace(server='reg.example.com/team', user='u', password='p', hubsecret='hub-1',
                               created_by=SimpleNamespace(username='alice'))
        info = ni.save_notebook_image(
            self.notebook, k8s, repositories=[repo],
            target_image='reg.example.com/team/jupyter-user:nb-1', username='alice')
        self.assertEqual(info['pod_name'], 'notebook-commit-alice-5')
        self.assertEqual(info['namespace'], 'jupyter')
        self.assertEqual(info['node_name'], 'node-1')
        self.assertEqual(info['container_id'], 'abc123')
        self.assertEqual(len(k8s.created_debug_pods), 1)
        call = k8s.created_debug_pods[0]
        self.assertEqual(call['name'], 'notebook-commit-alice-5')
        self.assertEqual(call['node_name'], 'node-1')
        self.assertTrue(call['privileged'])
        self.assertEqual(call['volume_mount'], '/var/run/docker.sock:/var/run/docker.sock')
        self.assertEqual(call['labels']['pod-type'], 'notebook-save')
        self.assertEqual(call['command'][0], 'sh')
        self.assertIn('docker commit "$@" abc123 reg.example.com/team/jupyter-user:nb-1', call['command'][2])
        self.assertIn('hub-1', call['image_pull_secrets'])

    def test_save_notebook_image_nerdctl(self):
        self.cluster['CONTAINER_CLI'] = 'nerdctl'
        k8s = _FakeK8s(_pod(cid='containerd://cid-77'))
        repo = SimpleNamespace(server='reg.example.com/team', user='u', password='p', hubsecret='',
                               created_by=SimpleNamespace(username='alice'))
        info = ni.save_notebook_image(self.notebook, k8s, repositories=[repo],
                                      target_image='reg.example.com/team/jupyter-user:nb-1', username='alice')
        self.assertEqual(info['container_id'], 'cid-77')
        call = k8s.created_debug_pods[0]
        self.assertEqual(call['volume_mount'], '/run/containerd/containerd.sock:/run/containerd/containerd.sock')
        self.assertIn('nerdctl --namespace k8s.io commit', call['command'][2])
        self.assertEqual(info['target_image'], 'reg.example.com/team/jupyter-user:nb-1')

    def test_save_requires_running_pod(self):
        with self.assertRaises(ValueError):
            ni.save_notebook_image(self.notebook, _FakeK8s(None), repositories=[], username='alice')


class _DummyView(NotebookImageMixin):
    pass


class TestNotebookImageMixin(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder_user_model()).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        tag = uuid.uuid4().hex[:8]
        self.project = Project(name='zz-nbimg-proj-' + tag, describe='nb image test', type='org', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.project_id = self.project.id
        self.notebook = Notebook(
            project_id=self.project.id, name='zz-nbimg-' + tag, namespace='jupyter',
            images='notebook:base', volume_mount='kubeflow-user-workspace(pvc):/mnt', expand='{}',
        )
        if self.admin_id:
            self.notebook.created_by_fk = self.admin_id
        db.session.add(self.notebook)
        db.session.commit()
        self.notebook_id = self.notebook.id
        self.info = {
            'pod_name': 'notebook-commit-admin-1', 'namespace': 'jupyter',
            'target_image': 'reg/jupyter-user:' + self.notebook.name,
            'container_id': 'cid', 'node_name': 'node-1',
        }

    def tearDown(self):
        db.session.rollback()
        db.session.query(Notebook).filter_by(id=self.notebook_id).delete()
        db.session.query(Project).filter(Project.id == self.project_id).delete()
        db.session.commit()

    def _call(self, username='admin', is_admin=True, payload=None):
        view = _DummyView()
        url = '/notebook_modelview/api/saved_image/%s' % self.notebook_id
        with app.test_request_context(url, method='POST', json=payload or {}):
            g.user = SimpleNamespace(username=username, id='1', get_id=lambda: '1',
                                     is_admin=lambda: is_admin)
            ret = view.saved_image(self.notebook_id)
            if isinstance(ret, tuple):
                return ret
            return ret, 200

    @mock.patch('myapp.views.notebook_image_mixin.save_notebook_image')
    @mock.patch('myapp.utils.py.py_k8s.K8s')
    @mock.patch('myapp.tasks.async_task.check_notebook_commit')
    def test_saved_image_success(self, mock_task, mock_k8s, mock_save):
        mock_k8s.return_value = _FakeK8s()
        mock_save.return_value = self.info
        response, status = self._call()
        self.assertEqual(status, 200)
        data = response.get_json()
        self.assertEqual(data['status'], 0)
        self.assertEqual(data['result']['target_image'], self.info['target_image'])
        self.assertEqual(data['result']['pod_name'], self.info['pod_name'])
        mock_save.assert_called_once()
        self.assertEqual(mock_save.call_args.kwargs['username'], 'admin')
        mock_task.apply_async.assert_called_once_with(kwargs={
            'notebook_id': self.notebook_id,
            'target_image': self.info['target_image'],
        })

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_saved_image_unauthorized(self, mock_k8s):
        response, status = self._call(username='stranger', is_admin=False)
        self.assertEqual(status, 403)
        self.assertEqual(response.get_json()['status'], -1)

    @mock.patch('myapp.views.notebook_image_mixin.save_notebook_image')
    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_saved_image_value_error(self, mock_k8s, mock_save):
        mock_k8s.return_value = _FakeK8s()
        mock_save.side_effect = ValueError('没有发现正在运行的 notebook 容器')
        response, status = self._call()
        self.assertEqual(status, 400)
        data = response.get_json()
        self.assertEqual(data['status'], -1)
        self.assertIn('没有发现正在运行', data['message'])

    @mock.patch('myapp.views.notebook_image_mixin.save_notebook_image')
    @mock.patch('myapp.utils.py.py_k8s.K8s')
    @mock.patch('myapp.tasks.async_task.check_notebook_commit')
    def test_saved_image_missing_notebook(self, mock_task, mock_k8s, mock_save):
        view = _DummyView()
        with app.test_request_context('/notebook_modelview/api/saved_image/999999', method='POST', json={}):
            g.user = SimpleNamespace(username='admin', id='1', get_id=lambda: '1', is_admin=lambda: True)
            ret = view.saved_image(999999)
            response, status = ret if isinstance(ret, tuple) else (ret, 200)
        self.assertEqual(status, 404)
        self.assertEqual(response.get_json()['status'], -1)


def appbuilder_user_model():
    from myapp import appbuilder
    return appbuilder.sm.user_model


if __name__ == '__main__':
    unittest.main()
