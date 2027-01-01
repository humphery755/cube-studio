"""L62-1 推理服务指标 API 测试：/metrics/<id>（Prometheus mock）+ /metrics/model（metric.json/CSV）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_metrics_api.py'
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

from myapp import app, appbuilder, db
from myapp.models.model_serving import InferenceService
from myapp.models.model_team import Project
from myapp.utils.inference_metrics import PrometheusQueryError
from myapp.views.inference_metrics_mixin import InferenceMetricsMixin


class _AllowView(InferenceMetricsMixin):
    def check_edit_permission(self, item):
        return True


class _DenyView(InferenceMetricsMixin):
    def check_edit_permission(self, item):
        return False


class TestInferenceMetricsApi(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        tag = uuid.uuid4().hex[:8]
        self.project = Project(name='zz-metrics-proj-' + tag, describe='metrics test', type='model', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.project_id = self.project.id
        self.service = InferenceService(
            project_id=self.project.id, name='zz-metrics-svc-' + tag, label='metrics', namespace='service',
            service_type='vllm', model_name='zz-metrics-model-' + tag, model_version='v1',
            images='vllm/vllm-openai:v0.8.5.post1', command='echo', env='',
            ports='8000', resource_memory='16G', resource_cpu='4', resource_gpu='1',
            min_replicas=1, max_replicas=1, host='', health='8000:/v1/models',
            metrics='', model_status='online', expand='{}',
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

    def _call(self, view, method, *args, url='/inferenceservice_modelview/api/metrics/1',
              http_method='GET', payload=None):
        with app.test_request_context(url, method=http_method, json=payload):
            g.user = SimpleNamespace(username='admin', id='1', get_id=lambda: '1', is_admin=lambda: True)
            ret = getattr(view, method)(*args)
            if isinstance(ret, tuple):
                response, status = ret
                return (response.get_json() if hasattr(response, 'get_json') else response), status
            return ret.get_json(), 200

    @mock.patch('myapp.views.inference_metrics_mixin.collect_service_metrics')
    def test_metrics_endpoint(self, mock_collect):
        mock_collect.return_value = {'qps': 12.5, 'throughput': 1024.0,
                                     'latency_p95': 35.2, 'gpu_utilization': 60.0}
        data, status = self._call(_AllowView(), 'inference_metrics', self.service_id,
                                  url='/inferenceservice_modelview/api/metrics/%s' % self.service_id)
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        self.assertEqual(data['result']['name'], self.service_name)
        self.assertEqual(data['result']['metrics']['qps'], 12.5)

    @mock.patch('myapp.views.inference_metrics_mixin.collect_service_metrics')
    def test_metrics_prometheus_down_returns_502(self, mock_collect):
        mock_collect.side_effect = PrometheusQueryError('Prometheus 请求失败')
        data, status = self._call(_AllowView(), 'inference_metrics', self.service_id,
                                  url='/inferenceservice_modelview/api/metrics/%s' % self.service_id)
        self.assertEqual(status, 502)
        self.assertEqual(data['status'], -1)
        self.assertIn('Prometheus', data['message'])

    def test_metrics_missing_and_denied(self):
        data, status = self._call(_AllowView(), 'inference_metrics', 999999,
                                  url='/inferenceservice_modelview/api/metrics/999999')
        self.assertEqual(status, 404)
        data, status = self._call(_DenyView(), 'inference_metrics', self.service_id,
                                  url='/inferenceservice_modelview/api/metrics/%s' % self.service_id)
        self.assertEqual(status, 403)
        self.assertEqual(data['status'], -1)

    def test_model_metrics_endpoint(self):
        content = 'epoch,loss\n1,0.5\n2,0.2\n'
        data, status = self._call(_AllowView(), 'inference_model_metrics',
                                  url='/inferenceservice_modelview/api/metrics/model',
                                  http_method='POST', payload={'content': content, 'title': '训练曲线'})
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], 0)
        items = data['result']['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['groupContent']['type'], 'echart')
        option = json.loads(items[0]['groupContent']['value'])
        self.assertEqual(option['title']['text'], '训练曲线')
        self.assertEqual(option['series'][0]['data'], [0.5, 0.2])
        data, status = self._call(_AllowView(), 'inference_model_metrics',
                                  url='/inferenceservice_modelview/api/metrics/model',
                                  http_method='POST', payload={})
        self.assertEqual(status, 400)
        self.assertEqual(data['status'], -1)


if __name__ == '__main__':
    unittest.main()
