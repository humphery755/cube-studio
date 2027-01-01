"""L63-2 推理服务增强 API 测试：/traffic/plan、/traffic/host/validate、/traffic/apply（k8s 全 mock）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_traffic_api.py'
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
from myapp.views.inference_traffic_mixin import InferenceTrafficMixin


class _AllowView(InferenceTrafficMixin):
    def check_edit_permission(self, item):
        return True


class _DenyView(InferenceTrafficMixin):
    def check_edit_permission(self, item):
        return False


class _FakeCustomObjectsApi:
    def __init__(self):
        self.calls = []
        self.existing = set()

    def get_namespaced_custom_object(self, **kwargs):
        if (kwargs['plural'], kwargs['name']) not in self.existing:
            raise ApiException(status=404, reason='Not Found')
        return {}

    def create_namespaced_custom_object(self, **kwargs):
        self.calls.append(('create', kwargs['plural'], kwargs['body']['metadata']['name'], kwargs['body']))
        self.existing.add((kwargs['plural'], kwargs['body']['metadata']['name']))
        return kwargs['body']

    def replace_namespaced_custom_object(self, **kwargs):
        self.calls.append(('replace', kwargs['plural'], kwargs['name'], kwargs['body']))
        return kwargs['body']


class _FakeAutoscale:
    def __init__(self):
        self.calls = []

    def read_namespaced_horizontal_pod_autoscaler(self, name, namespace):
        raise ApiException(status=404, reason='Not Found')

    def create_namespaced_horizontal_pod_autoscaler(self, namespace, body):
        self.calls.append(('create', namespace, body))
        return body


class _FakeApps:
    def __init__(self):
        self.calls = []

    def patch_namespaced_deployment(self, **kwargs):
        self.calls.append(kwargs)
        return kwargs['body']


class _FakeK8s:
    def __init__(self):
        self.CustomObjectsApi = _FakeCustomObjectsApi()
        self.autoscalev2 = _FakeAutoscale()
        self.AppsV1Api = _FakeApps()
        self.v1 = SimpleNamespace(api_client=SimpleNamespace())


class _FakeSchedulingApi:
    instances = []

    def __init__(self, api_client):
        self.api_client = api_client
        self.calls = []
        _FakeSchedulingApi.instances.append(self)

    def read_priority_class(self, name):
        raise ApiException(status=404, reason='Not Found')

    def create_priority_class(self, body):
        self.calls.append(('create', body))
        return body


class TestTrafficApi(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        tag = uuid.uuid4().hex[:8]
        self.project = Project(name='zz-traffic-proj-' + tag, describe='traffic test', type='model', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.project_id = self.project.id
        self.service = InferenceService(
            project_id=self.project.id, name='zz-traffic-svc-' + tag, label='traffic', namespace='service',
            service_type='vllm', model_name='zz-traffic-model-' + tag, model_version='v1',
            images='vllm/vllm-openai:v0.8.5.post1', command='echo', env='',
            ports='8000', resource_memory='16G', resource_cpu='4', resource_gpu='1',
            min_replicas=1, max_replicas=4, host='', health='8000:/v1/models',
            metrics='', model_status='online',
            canary='svc-b:20%', shadow='svc-shadow:5%', hpa='cpu:50%', priority=1,
            inference_config='---config.json\n[{}]', volume_mount='pvc(pvc):/mnt',
            expand=json.dumps({
                'single_pod_rollout': True,
                'header_routes': [{'header': 'x-canary', 'value': 'v2', 'service': 'svc-v2'}],
            }),
        )
        if self.admin_id:
            self.service.created_by_fk = self.admin_id
        db.session.add(self.service)
        db.session.commit()
        self.service_id = self.service.id
        self.service_name = self.service.name

    def tearDown(self):
        db.session.rollback()
        db.session.query(InferenceService).filter_by(id=self.service_id).delete()
        db.session.query(Project).filter_by(id=self.project_id).delete()
        db.session.commit()

    def _call(self, view, method, *args, url='/inferenceservice_modelview/api/traffic/plan/1',
              method_http='POST', json_payload=None, query_string=''):
        with app.test_request_context(url + query_string, method=method_http, json=json_payload):
            g.user = SimpleNamespace(username='admin', id='1', get_id=lambda: '1', is_admin=lambda: True)
            ret = getattr(view, method)(*args)
            if isinstance(ret, tuple):
                response = ret[0]
                status = ret[1]
                return (response.get_json() if hasattr(response, 'get_json') else response), status
            return ret.get_json(), 200

    def test_plan_endpoint(self):
        data, status = self._call(_AllowView(), 'traffic_plan', self.service_id,
                                  url='/inferenceservice_modelview/api/traffic/plan/%s' % self.service_id,
                                  method_http='GET')
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        plan = data['result']
        self.assertEqual(plan['service']['name'], self.service_name)
        self.assertEqual(plan['service']['namespace'], 'service')
        vs = plan['virtual_service']
        self.assertEqual(vs['kind'], 'VirtualService')
        self.assertEqual(vs['spec']['http'][0]['match'][0]['headers'], {'x-canary': {'exact': 'v2'}})
        default_rule = vs['spec']['http'][1]
        self.assertEqual([r['weight'] for r in default_rule['route']], [20, 80])
        self.assertEqual(default_rule['mirror']['host'], 'svc-shadow.service.svc.cluster.local')
        self.assertEqual(default_rule['mirrorPercentage'], {'value': 5})
        self.assertEqual(plan['hpa']['kind'], 'HorizontalPodAutoscaler')
        self.assertEqual(plan['hpa']['spec']['maxReplicas'], 4)
        self.assertEqual(plan['priority_class']['metadata']['name'], 'inference-high')
        self.assertEqual(plan['deployment_strategy']['rollingUpdate'], {'maxSurge': 0, 'maxUnavailable': 1})
        self.assertEqual(plan['configmap']['data'], {'config.json': '[{}]'})

    def test_plan_accepts_host_override_and_rejects_bad_host(self):
        data, status = self._call(
            _AllowView(), 'traffic_plan', self.service_id,
            url='/inferenceservice_modelview/api/traffic/plan/%s' % self.service_id,
            method_http='POST', json_payload={'host': 'https://Custom.Local.com:8080/path'})
        self.assertEqual(status, 200)
        self.assertEqual(data['result']['service']['host'], 'custom.local.com')
        data, status = self._call(
            _AllowView(), 'traffic_plan', self.service_id,
            url='/inferenceservice_modelview/api/traffic/plan/%s' % self.service_id,
            method_http='POST', json_payload={'host': 'bad_host'})
        self.assertEqual(status, 400)
        self.assertEqual(data['status'], -1)

    def test_plan_missing_and_denied(self):
        data, status = self._call(_AllowView(), 'traffic_plan', 999999,
                                  url='/inferenceservice_modelview/api/traffic/plan/999999')
        self.assertEqual(status, 404)
        self.assertEqual(data['status'], -1)
        data, status = self._call(_DenyView(), 'traffic_plan', self.service_id,
                                  url='/inferenceservice_modelview/api/traffic/plan/%s' % self.service_id)
        self.assertEqual(status, 403)
        self.assertEqual(data['status'], -1)

    def test_validate_host_endpoint(self):
        data, status = self._call(
            _AllowView(), 'traffic_validate_host',
            url='/inferenceservice_modelview/api/traffic/host/validate',
            json_payload={'host': 'svc-a.service.local.com', 'service_id': self.service_id})
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        self.assertEqual(data['result']['host'], 'svc-a.service.local.com')
        self.assertTrue(data['result']['matches_wildcard'])
        data, status = self._call(
            _AllowView(), 'traffic_validate_host',
            url='/inferenceservice_modelview/api/traffic/host/validate',
            json_payload={'host': 'svc-a.other.com', 'service_domain': 'local.com', 'strict_suffix': True})
        self.assertEqual(status, 400)
        self.assertEqual(data['status'], -1)

    @mock.patch('kubernetes.client.SchedulingV1Api', _FakeSchedulingApi)
    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_apply_endpoint(self, mock_k8s_cls):
        _FakeSchedulingApi.instances = []
        fake_k8s = _FakeK8s()
        mock_k8s_cls.return_value = fake_k8s
        data, status = self._call(
            _AllowView(), 'traffic_apply', self.service_id,
            url='/inferenceservice_modelview/api/traffic/apply/%s' % self.service_id)
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        kinds = [item['kind'] for item in data['result']['applied']]
        self.assertIn('VirtualService', kinds)
        self.assertIn('HorizontalPodAutoscaler', kinds)
        self.assertIn('PriorityClass', kinds)
        self.assertEqual(len(fake_k8s.CustomObjectsApi.calls), 1)
        self.assertEqual(fake_k8s.CustomObjectsApi.calls[0][1], 'virtualservices')
        self.assertEqual(len(fake_k8s.autoscalev2.calls), 1)
        self.assertEqual(len(fake_k8s.AppsV1Api.calls), 1)
        self.assertEqual(fake_k8s.AppsV1Api.calls[0]['body']['spec']['strategy']['rollingUpdate'],
                         {'maxSurge': 0, 'maxUnavailable': 1})
        self.assertEqual(len(_FakeSchedulingApi.instances), 1)
        self.assertEqual(_FakeSchedulingApi.instances[0].calls[0][1]['metadata']['name'], 'inference-high')

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_apply_denied(self, mock_k8s_cls):
        data, status = self._call(
            _DenyView(), 'traffic_apply', self.service_id,
            url='/inferenceservice_modelview/api/traffic/apply/%s' % self.service_id)
        self.assertEqual(status, 403)
        mock_k8s_cls.assert_not_called()


if __name__ == '__main__':
    unittest.main()
