"""M2 多版本回滚：POST /inferenceservice_modelview/api/rollback/<version_id>

以历史版本完整配置重新部署并复用原域名，产生新版本记录不覆盖历史；权限同服务编辑。
k8s 调用打桩（不触真实集群）。
运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_rollback.py'
"""
import os
import sys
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


def _view():
    return next(v for v in appbuilder.baseviews if isinstance(v, InferenceService_ModelView_Api))


def _admin():
    return db.session.query(appbuilder.sm.user_model).filter_by(username='admin').first()


class TestInferenceRollback(unittest.TestCase):
    def setUp(self):
        admin = _admin()
        self.admin_id = admin.id if admin else None
        self.project = Project(name='zz-m2-proj', describe='m2 test', type='model', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        # 历史版本 v1（目标回滚对象）
        self.v1 = InferenceService(
            project_id=self.project.id, name='zz-m2-model-v1', label='m2 model',
            namespace='service', service_type='vllm', model_name='zz-m2-model',
            model_version='v1', model_path='/models/zz', model_type='llm',
            images='vllm/vllm-openai:v0.8.5.post1',
            command='python3 -m vllm.entrypoints.openai.api_server --model $KUBEFLOW_MODEL_PATH --port 8000',
            env='HF_ENDPOINT=https://hf-mirror.com', ports='8000', resource_memory='16G',
            resource_cpu='4', resource_gpu='2', min_replicas=1, max_replicas=3,
            host='zz-m2-model-v1.service.local.com', health='8000:/v1/models',
            metrics='', model_status='offline', expand='{}',
        )
        if self.admin_id:
            self.v1.created_by_fk = self.admin_id
        db.session.add(self.v1)
        db.session.commit()
        self.v1_id = self.v1.id
        # rollback 过程中的 commit 会使实例过期分离，先快照 v1 的期望值
        self.v1_snapshot = {
            'model_name': self.v1.model_name, 'images': self.v1.images, 'command': self.v1.command,
            'env': self.v1.env, 'model_path': self.v1.model_path, 'resource_gpu': self.v1.resource_gpu,
            'resource_memory': self.v1.resource_memory, 'ports': self.v1.ports,
            'health': self.v1.health, 'host': self.v1.host,
        }
        # 当前在线版本 v2（rollback 后应被灰度替换下线，但历史记录不被覆盖）
        self.v2 = InferenceService(
            project_id=self.project.id, name='zz-m2-model-v2', label='m2 model',
            namespace='service', service_type='vllm', model_name='zz-m2-model',
            model_version='v2', model_path='/models/zz', model_type='llm',
            images='vllm/vllm-openai:latest', command='echo v2', env='',
            ports='8000', resource_memory='32G', resource_cpu='8', resource_gpu='4',
            min_replicas=1, max_replicas=5, host='zz-m2-model-v2.service.local.com',
            health='8000:/v1/models', metrics='', model_status='online', expand='{}',
        )
        if self.admin_id:
            self.v2.created_by_fk = self.admin_id
        db.session.add(self.v2)
        db.session.commit()

    def tearDown(self):
        db.session.rollback()
        db.session.query(InferenceService).filter(InferenceService.model_name == 'zz-m2-model').delete()
        db.session.query(Project).filter(Project.name == 'zz-m2-proj').delete()
        db.session.commit()

    def _call(self, version_id, username='admin', is_admin=True):
        view = _view()
        with app.test_request_context('/inferenceservice_modelview/api/rollback/%s' % version_id, method='POST'):
            g.user = SimpleNamespace(username=username, id='1', get_id=lambda: '1', is_admin=lambda: is_admin)
            return view.rollback(version_id).get_json()

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    @mock.patch('myapp.tasks.async_task.upgrade_service')
    def test_rollback_creates_new_version_with_full_config(self, mock_upgrade, mock_k8s):
        ret = self._call(self.v1_id)
        self.assertEqual(ret['status'], 0)
        new_id = ret['result']['id']

        new = db.session.query(InferenceService).filter_by(id=new_id).first()
        self.assertIsNotNone(new)
        # 新版本记录沿用 v1 完整配置
        self.assertEqual(new.model_name, self.v1_snapshot['model_name'])
        self.assertEqual(new.images, self.v1_snapshot['images'])
        self.assertEqual(new.command, self.v1_snapshot['command'])
        self.assertEqual(new.env, self.v1_snapshot['env'])
        self.assertEqual(new.model_path, self.v1_snapshot['model_path'])
        self.assertEqual(new.resource_gpu, self.v1_snapshot['resource_gpu'])
        self.assertEqual(new.resource_memory, self.v1_snapshot['resource_memory'])
        self.assertEqual(new.ports, self.v1_snapshot['ports'])
        self.assertEqual(new.health, self.v1_snapshot['health'])
        self.assertEqual(new.host, self.v1_snapshot['host'])  # 复用原域名
        # 不回滚到旧的 v1 版本号（避免 name/model_version 冲突），产生新版本记录
        self.assertNotEqual(new.model_version, 'v1')
        self.assertEqual(new.model_status, 'online')  # 生产语义部署
        self.assertIn('rollback from v1', new.deploy_history)
        # 审计可追溯
        self.assertIn('id=%s' % self.v1_id, new.deploy_history)

        # 灰度替换语义已触发：upgrade_service 任务被下发
        mock_upgrade.apply_async.assert_called_once()

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    @mock.patch('myapp.tasks.async_task.upgrade_service')
    def test_historical_rows_not_overwritten(self, mock_upgrade, mock_k8s):
        self._call(self.v1_id)
        v1_back = db.session.query(InferenceService).filter_by(id=self.v1_id).first()
        v2_back = db.session.query(InferenceService).filter_by(name='zz-m2-model-v2').first()
        self.assertEqual(v1_back.model_version, 'v1')
        self.assertEqual(v2_back.model_version, 'v2')
        self.assertEqual(v2_back.model_status, 'online')  # 历史记录不被覆盖（下线由灰度任务异步执行）

    def test_non_creator_denied(self):
        ret = self._call(self.v1_id, username='stranger', is_admin=False)
        self.assertEqual(ret['status'], -1)
        self.assertIn('仅服务创建者或管理员', ret['message'])

    def test_missing_version(self):
        ret = self._call('999999')
        self.assertEqual(ret['status'], -1)
        self.assertIn('历史版本不存在', ret['message'])

    def test_next_version_avoids_existing_version(self):
        from myapp.views.inference_serving_mixin import next_model_version
        v1st = next_model_version('zz-m2-model')
        # 落一个占用该版本号的行后，下一次必须给出不同版本
        occupied = InferenceService(
            project_id=self.project.id, name='zz-m2-model-x1', label='x',
            namespace='service', service_type='vllm', model_name='zz-m2-model',
            model_version=v1st, images='img', model_status='offline', expand='{}',
        )
        db.session.add(occupied)
        db.session.commit()
        v2nd = next_model_version('zz-m2-model')
        self.assertNotEqual(v1st, v2nd)


if __name__ == '__main__':
    unittest.main()