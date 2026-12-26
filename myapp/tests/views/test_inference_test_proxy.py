"""M1 推理服务在线测试：后端透传代理端点

POST /inferenceservice_modelview/api/test/proxy —— 服务端转发到集群内服务地址(规避浏览器 CORS)，
offline 服务显式报错非空转。上游 requests 打桩（不触真实网络）。
运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_test_proxy.py'
"""
import os
import sys
import json
import unittest
from types import SimpleNamespace
from unittest import mock
from flask import g

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder, db
from myapp.views.view_inferenceserving import InferenceService_ModelView_Api
from myapp.models.model_serving import InferenceService
from myapp.models.model_team import Project
from myapp.views.inference_serving_mixin import CHAT_SERVICE_TYPES


def _view():
    return next(v for v in appbuilder.baseviews if isinstance(v, InferenceService_ModelView_Api))


class TestInferenceTestProxy(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        self.project = Project(name='zz-m1-proj', describe='m1 test', type='model', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.svc = InferenceService(
            project_id=self.project.id, name='zz-m1-svc', label='m1', namespace='service',
            service_type='vllm', model_name='zz-m1-model', model_version='v1',
            images='vllm/vllm-openai:v0.8.5.post1', command='echo', env='',
            ports='8000', resource_memory='16G', resource_cpu='4', resource_gpu='2',
            min_replicas=1, max_replicas=1, host='', health='8000:/v1/models',
            metrics='', model_status='online', expand='{}',
        )
        if self.admin_id:
            self.svc.created_by_fk = self.admin_id
        db.session.add(self.svc)
        db.session.commit()
        self.svc_id = self.svc.id

    def tearDown(self):
        db.session.rollback()
        db.session.query(InferenceService).filter(InferenceService.model_name == 'zz-m1-model').delete()
        db.session.query(Project).filter(Project.name == 'zz-m1-proj').delete()
        db.session.commit()

    def _call(self, payload, username='admin', is_admin=True):
        view = _view()
        with app.test_request_context('/inferenceservice_modelview/api/test/proxy', method='POST', json=payload):
            g.user = SimpleNamespace(username=username, id='1', get_id=lambda: '1', is_admin=lambda: is_admin)
            return view.inference_test_proxy().get_json()

    def test_chat_types_defined(self):
        """chat 类类型集合：LLM 推理 6 类均为 OpenAI 兼容"""
        for t in ('vllm', 'vllm-distributed', 'ollama', 'triton-llm', 'mindie', 'mindie-distributed'):
            self.assertIn(t, CHAT_SERVICE_TYPES)
        self.assertNotIn('tfserving', CHAT_SERVICE_TYPES)

    def test_offline_service_rejected(self):
        db.session.query(InferenceService).filter_by(id=self.svc_id).update({'model_status': 'offline'})
        db.session.commit()
        ret = self._call({'service_id': self.svc_id})
        self.assertEqual(ret['status'], -1)
        self.assertIn('服务未上线', ret['message'])

    def test_missing_service(self):
        ret = self._call({'service_id': 999999})
        self.assertEqual(ret['status'], -1)
        self.assertIn('不存在', ret['message'])
        ret = self._call({})
        self.assertEqual(ret['status'], -1)
        self.assertIn('service_id', ret['message'])

    def test_non_creator_denied(self):
        ret = self._call({'service_id': self.svc_id}, username='stranger', is_admin=False)
        self.assertEqual(ret['status'], -1)
        self.assertIn('仅服务创建者或管理员', ret['message'])

    @mock.patch('myapp.views.inference_serving_mixin.requests')
    def test_proxy_forwards_to_cluster_internal_url(self, mock_requests):
        mock_requests.RequestException = Exception
        resp_mock = mock.MagicMock()
        resp_mock.status_code = 200
        resp_mock.text = '{"choices": []}'
        mock_requests.request.return_value = resp_mock
        ret = self._call({
            'service_id': self.svc_id,
            'path': '/v1/chat/completions',
            'method': 'POST',
            'body': {'model': 'zz-m1-model', 'messages': [{'role': 'user', 'content': 'hi'}]},
        })
        self.assertEqual(ret['status'], 0)
        self.assertEqual(ret['result']['http_status'], 200)
        self.assertGreaterEqual(ret['result']['elapsed_ms'], 0)
        self.assertEqual(ret['result']['text'], '{"choices": []}')
        # 转发地址为集群内域名: http://<服务名>.<namespace>.svc.cluster.local:<端口><path>
        url = mock_requests.request.call_args[0][1]
        self.assertEqual(url, 'http://zz-m1-svc.service.svc.cluster.local:8000/v1/chat/completions')
        self.assertEqual(mock_requests.request.call_args[1]['json']['model'], 'zz-m1-model')

    @mock.patch('myapp.views.inference_serving_mixin.requests')
    def test_proxy_stream_passthrough(self, mock_requests):
        chunk = b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
        upstream = mock.MagicMock()
        upstream.__enter__.return_value = upstream
        upstream.status_code = 200
        upstream.iter_content.return_value = iter([chunk])
        mock_requests.post.return_value = upstream
        view = _view()
        with app.test_request_context('/inferenceservice_modelview/api/test/proxy', method='POST',
                                      json={'service_id': self.svc_id, 'path': '/v1/chat/completions',
                                            'body': {'model': 'zz-m1-model'}, 'stream': True}):
            g.user = SimpleNamespace(username='admin', id='1', get_id=lambda: '1', is_admin=lambda: True)
            resp = view.inference_test_proxy()
        self.assertEqual(resp.content_type, 'text/event-stream')
        body = b''.join(resp.response)
        self.assertIn(b'data: {"choices"', body)
        url = mock_requests.post.call_args[0][0]
        self.assertEqual(url, 'http://zz-m1-svc.service.svc.cluster.local:8000/v1/chat/completions')


if __name__ == '__main__':
    unittest.main()