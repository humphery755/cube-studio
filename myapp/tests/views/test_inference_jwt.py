"""L63-11 推理服务 JWT 认证视图层测试：保存钩子（jwt 自动补 istio/密钥）、下发/清理、密钥查询端点。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_jwt.py'
"""
import json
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
from myapp.models.model_serving import InferenceService
from myapp.models.model_team import Project
from myapp.utils import inference_sidecar as sidecar
from myapp.views.inference_sidecar_mixin import InferenceSidecarMixin


class _Base:
    def __init__(self):
        self.calls = []

    def pre_add(self, item):
        self.calls.append(('base_pre_add', item.sidecar))

    def pre_update(self, item):
        self.pre_add(item)
        self.calls.append(('base_pre_update', item.sidecar))


class _HookView(InferenceSidecarMixin, _Base):
    def check_edit_permission(self, item):
        return True


class _DenyView(InferenceSidecarMixin):
    def check_edit_permission(self, item):
        return False


class _FakeCustomObjectsApi:
    def __init__(self):
        self.calls = []
        self.existing = set()

    def get_namespaced_custom_object(self, **kwargs):
        key = (kwargs['plural'], kwargs['name'])
        if key not in self.existing:
            raise ApiException(status=404, reason='Not Found')
        return {}

    def create_namespaced_custom_object(self, **kwargs):
        self.calls.append(('create', kwargs['plural'], kwargs['body']['metadata']['name']))
        self.existing.add((kwargs['plural'], kwargs['body']['metadata']['name']))
        return kwargs['body']

    def replace_namespaced_custom_object(self, **kwargs):
        self.calls.append(('replace', kwargs['plural'], kwargs['name']))
        return kwargs['body']

    def delete_namespaced_custom_object(self, **kwargs):
        self.calls.append(('delete', kwargs['plural'], kwargs['name']))
        key = (kwargs['plural'], kwargs['name'])
        if key not in self.existing:
            raise ApiException(status=404, reason='Not Found')
        self.existing.discard(key)


class TestSidecarHooks(unittest.TestCase):
    def test_pre_add_normalizes_and_generates_keys(self):
        view = _HookView()
        item = SimpleNamespace(name='svc-jwt', sidecar='jwt', expand='{}')
        view.pre_add(item)
        self.assertEqual(item.sidecar, 'jwt,istio')
        expand = json.loads(item.expand)
        self.assertEqual(expand['public_key']['kid'], 'svc-jwt')
        self.assertEqual(expand['private_key']['kid'], 'svc-jwt')
        self.assertEqual(len(view.calls), 1)
        self.assertEqual(view.calls[0][0], 'base_pre_add')
        # 幂等：再次 pre_add 不换密钥
        first_n = expand['public_key']['n']
        view.pre_add(item)
        self.assertEqual(json.loads(item.expand)['public_key']['n'], first_n)

    def test_pre_update_chains_base_and_syncs(self):
        view = _HookView()
        item = SimpleNamespace(name='svc-jwt2', sidecar='istio,jwt', expand='{}')
        view.pre_update(item)
        expand = json.loads(item.expand)
        self.assertIn('public_key', expand)
        self.assertEqual([c[0] for c in view.calls], ['base_pre_add', 'base_pre_update'])

    def test_pre_add_drops_keys_when_jwt_removed(self):
        view = _HookView()
        item = SimpleNamespace(name='svc-jwt3', sidecar='jwt', expand='{}')
        view.pre_add(item)
        self.assertIn('public_key', json.loads(item.expand))
        item.sidecar = 'istio'
        view.pre_add(item)
        stored = json.loads(item.expand)
        self.assertNotIn('public_key', stored)
        self.assertNotIn('private_key', stored)

    def test_pre_add_rejects_gateway_sidecar(self):
        view = _HookView()
        item = SimpleNamespace(name='svc-bad', sidecar='rate_limit', expand='{}')
        with self.assertRaises(ValueError):
            view.pre_add(item)


class TestJwtRuntimeAndApi(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        tag = uuid.uuid4().hex[:8]
        self.project = Project(name='zz-jwt-proj-' + tag, describe='jwt test', type='model', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.project_id = self.project.id
        self.service = InferenceService(
            project_id=self.project.id, name='zz-jwt-svc-' + tag, label='jwt', namespace='service',
            service_type='vllm', model_name='zz-jwt-model-' + tag, model_version='v1',
            images='vllm/vllm-openai:v0.8.5.post1', command='echo', env='',
            ports='8000', resource_memory='16G', resource_cpu='4', resource_gpu='2',
            min_replicas=1, max_replicas=1, host='', health='8000:/v1/models',
            metrics='', model_status='online', expand='{}', sidecar='jwt',
        )
        if self.admin_id:
            self.service.created_by_fk = self.admin_id
        sidecar.sync_jwt_state(self.service)
        db.session.add(self.service)
        db.session.commit()
        self.service_id = self.service.id
        self.service_name = self.service.name
        self.service_expand = self.service.expand

    def tearDown(self):
        db.session.rollback()
        db.session.query(InferenceService).filter_by(id=self.service_id).delete()
        db.session.query(Project).filter_by(id=self.project_id).delete()
        db.session.commit()

    def _call(self, view, method, *args):
        with app.test_request_context('/inferenceservice_modelview/api/jwt', method='POST'):
            g.user = SimpleNamespace(username='admin', id='1', get_id=lambda: '1', is_admin=lambda: True)
            ret = getattr(view, method)(*args)
            if isinstance(ret, tuple):
                return ret[0].get_json(), ret[1]
            return ret.get_json(), 200

    def test_jwt_keys_endpoint(self):
        data, status = self._call(_HookView(), 'jwt_keys', self.service_id)
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        result = data['result']
        self.assertTrue(result['jwt_enabled'])
        self.assertEqual(result['issuer'], self.service_name)
        self.assertEqual(result['public_key']['kid'], self.service_name)
        self.assertEqual(result['private_key']['kid'], self.service_name)
        self.assertIn('istio', result['sidecar'])

    def test_jwt_keys_missing_and_denied(self):
        data, status = self._call(_HookView(), 'jwt_keys', 999999)
        self.assertEqual(data['status'], -1)
        data, status = self._call(_DenyView(), 'jwt_keys', self.service_id)
        self.assertEqual(data['status'], -1)
        self.assertIn('创建者', data['message'])

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_jwt_apply_endpoint(self, mock_k8s_cls):
        api = _FakeCustomObjectsApi()
        mock_k8s_cls.return_value = SimpleNamespace(CustomObjectsApi=api)
        data, status = self._call(_HookView(), 'jwt_apply', self.service_id)
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        applied = data['result']['applied']
        self.assertEqual(len(applied), 2)
        self.assertEqual({a['kind'] for a in applied}, {'RequestAuthentication', 'AuthorizationPolicy'})
        self.assertEqual(len([c for c in api.calls if c[0] == 'create']), 2)

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_jwt_apply_requires_jwt_option(self, mock_k8s_cls):
        db.session.query(InferenceService).filter_by(id=self.service_id).update({'sidecar': 'istio'})
        db.session.commit()
        data, status = self._call(_HookView(), 'jwt_apply', self.service_id)
        self.assertEqual(data['status'], -1)
        self.assertIn('未开启 jwt', data['message'])
        mock_k8s_cls.assert_not_called()

    def test_apply_and_cleanup_runtime(self):
        view = _HookView()
        api = _FakeCustomObjectsApi()
        k8s = SimpleNamespace(CustomObjectsApi=api)
        service = SimpleNamespace(name='svc-a', namespace='service', sidecar='jwt',
                                  expand=self.service_expand)
        applied = view._apply_sidecar_runtime(k8s, service)
        self.assertEqual(len(applied), 2)
        api.existing = {('requestauthentications', 'svc-a'), ('authorizationpolicies', 'svc-a')}
        api.calls.clear()
        deleted = view._cleanup_sidecar_runtime(k8s, 'svc-a', 'service')
        names = {c[2] for c in api.calls if c[0] == 'delete'}
        self.assertEqual(names, {'svc-a', 'debug-svc-a', 'test-svc-a'})
        self.assertEqual(len(deleted), 6)

    def test_apply_runtime_skips_without_jwt(self):
        view = _HookView()
        service = SimpleNamespace(name='svc-a', namespace='service', sidecar='istio', expand='{}')
        self.assertEqual(view._apply_sidecar_runtime(SimpleNamespace(), service), [])


if __name__ == '__main__':
    unittest.main()
