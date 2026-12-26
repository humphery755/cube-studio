"""M5 对话入口：推理服务行操作「创建 chat 场景」

跳转 chat 场景创建页并预填 service_config.llm_url=http://<服务名>.<namespace>:8000/v1/（纯前端）。
后端入口 = operate_html 渲染出链接，带 name/namespace/ports/label/status 查询参数，供前端页读取。
运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_chat_entry.py'
"""
import os
import sys
import unittest
from types import SimpleNamespace
from flask import g

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder, db
from myapp.models.model_serving import InferenceService
from myapp.models.model_team import Project


class TestInferenceChatEntry(unittest.TestCase):
    def setUp(self):
        admin = db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()
        self.admin_id = admin.id if admin else None
        self.project = Project(name='zz-m5-proj', describe='m5 test', type='model', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        self.svc = InferenceService(
            project_id=self.project.id, name='zz-m5-svc', label='m5模型', namespace='service',
            service_type='vllm', model_name='zz-m5-model', model_version='v1',
            images='vllm/vllm-openai:v0.8.5.post1', command='echo', env='',
            ports='8000', resource_memory='2G', resource_cpu='2', resource_gpu='1',
            min_replicas=1, max_replicas=1, host='', health='', metrics='',
            model_status='online', expand='{}',
        )
        if self.admin_id:
            self.svc.created_by_fk = self.admin_id
        db.session.add(self.svc)
        db.session.commit()
        self.svc_id = self.svc.id

    def tearDown(self):
        db.session.rollback()
        db.session.query(InferenceService).filter(InferenceService.model_name == 'zz-m5-model').delete()
        db.session.query(Project).filter(Project.name == 'zz-m5-proj').delete()
        db.session.commit()

    def _html(self):
        with app.test_request_context('/'):
            g.user = SimpleNamespace(username='admin', id='1', is_admin=lambda: True)
            svc = db.session.query(InferenceService).filter_by(id=self.svc_id).first()
            return str(svc.operate_html)

    def test_operate_html_has_chat_scene_link_with_prefill_params(self):
        html = self._html()
        self.assertIn('创建 chat 场景', html)
        self.assertIn('/inferenceChatCreate?name=zz-m5-svc&namespace=service', html)
        self.assertIn('ports=', html)
        self.assertIn('status=online', html)

    def test_link_carries_first_port_for_llm_url(self):
        db.session.query(InferenceService).filter_by(id=self.svc_id).update({'ports': '11434'})
        db.session.commit()
        html = self._html()
        self.assertIn('ports=11434', html)

    def test_link_carries_offline_status_for_page_guard(self):
        db.session.query(InferenceService).filter_by(id=self.svc_id).update({'model_status': 'offline'})
        db.session.commit()
        html = self._html()
        self.assertIn('status=offline', html)


if __name__ == '__main__':
    unittest.main()