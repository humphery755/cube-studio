"""G2-4 pipeline 容器模板 env 注入：共享 -1 卡序→CUDA_VISIBLE_DEVICES、resource_rdma→RDMA 环境变量。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_pipeline_gpu_env.py'
"""
import json as _json
import os
import sys
import time
import unittest
from unittest import mock

from sqlalchemy import text

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()


class PipelineGpuEnvIntegrationTest(unittest.TestCase):
    """真实 DB 行渲染 workflow json：验证 G2-4 的 env 下发语义。"""

    NAME = 'sa-gpu-env-check-%d' % time.time()

    def _render(self, resource_gpu='0', gpu_card_seq='', resource_rdma='0'):
        from myapp import app, db
        from myapp.models.model_job import Pipeline, Task, Job_Template, Images
        from myapp.models.model_team import Project
        from myapp.views import view_pipeline
        project = db.session.query(Project).first()
        image = db.session.query(Images).first()
        admin_id = db.session.execute(text('select id from ab_user where username=:u'), {'u': 'admin'}).scalar()
        assert image and project, '库中无镜像/项目行，无法构造模板'
        jt = Job_Template(name='%s-jt' % self.NAME, describe='sa gpu env', images_id=image.id,
                          expand='{}', workdir='', entrypoint='echo', args='{}')
        pipeline = Pipeline(name=self.NAME, describe='sa gpu env', project_id=project.id,
                            dag_json='{"%s-task": {"task_id": "1"}}' % self.NAME,
                            expand='[]', parameter='{}', created_by_fk=admin_id)
        db.session.add(jt)
        db.session.add(pipeline)
        db.session.commit()
        task = Task(name='%s-task' % self.NAME, label='sa-gpu', job_template_id=jt.id,
                    pipeline_id=pipeline.id, args='{}',
                    resource_gpu=resource_gpu, resource_rdma=resource_rdma,
                    expand=_json.dumps({'gpu_card_seq': gpu_card_seq}) if gpu_card_seq else '')
        db.session.add(task)
        db.session.commit()
        try:
            from types import SimpleNamespace
            with app.test_request_context():
                from flask import g
                g.user = SimpleNamespace(username='admin', id=1)
                pipeline_file, _ = view_pipeline.dag_to_pipeline(pipeline, db.session)
            return _json.loads(pipeline_file)
        finally:
            db.session.rollback()
            db.session.query(Task).filter(Task.name == '%s-task' % self.NAME).delete()
            db.session.query(Pipeline).filter(Pipeline.name == self.NAME).delete()
            db.session.query(Job_Template).filter(Job_Template.name == '%s-jt' % self.NAME).delete()
            db.session.commit()

    def _container_env(self, wf_json, task_name):
        for t in wf_json['spec']['templates']:
            if t.get('name', '').startswith(task_name) and 'container' in t:
                envs = {e['name']: e.get('value') for e in t['container']['env'] if 'value' in e}
                return envs
        raise AssertionError('未找到任务 %s 的容器模板' % task_name)

    def test_shared_gpu_card_seq_sets_cuda_visible_devices(self):
        wf_json = self._render(resource_gpu='-1', gpu_card_seq='0,1')
        envs = self._container_env(wf_json, '%s-task' % self.NAME)
        self.assertEqual(envs['CUDA_VISIBLE_DEVICES'], '0,1')

    def test_whole_card_gpu_card_seq_is_ignored(self):
        # 整卡独占时设备插件不建议与资源请求并用：忽略参数且不注入 CUDA_VISIBLE_DEVICES
        wf_json = self._render(resource_gpu='2', gpu_card_seq='0,1')
        envs = self._container_env(wf_json, '%s-task' % self.NAME)
        self.assertNotIn('CUDA_VISIBLE_DEVICES', envs)

    def test_no_gpu_card_seq_no_env(self):
        wf_json = self._render(resource_gpu='-1', gpu_card_seq='')
        envs = self._container_env(wf_json, '%s-task' % self.NAME)
        self.assertNotIn('CUDA_VISIBLE_DEVICES', envs)

    def test_resource_rdma_injects_rdma_envs(self):
        from myapp import conf as _conf
        with mock.patch.dict(_conf, {'RDMA_RESOURCE_NAME': 'rdma/hca'}):
            wf_json = self._render(resource_gpu='1', resource_rdma='4')
        envs = self._container_env(wf_json, '%s-task' % self.NAME)
        self.assertEqual(envs['KFJ_TASK_RESOURCE_RDMA'], '4')
        self.assertEqual(envs['RDMA_RESOURCE_NAME'], 'rdma/hca')

    def test_rdma_env_when_config_empty(self):
        from myapp import conf as _conf
        with mock.patch.dict(_conf, {'RDMA_RESOURCE_NAME': ''}):
            wf_json = self._render(resource_gpu='1', resource_rdma='4')
        envs = self._container_env(wf_json, '%s-task' % self.NAME)
        self.assertEqual(envs['KFJ_TASK_RESOURCE_RDMA'], '4')
        self.assertEqual(envs.get('RDMA_RESOURCE_NAME', ''), '')

    def test_no_rdma_no_env(self):
        wf_json = self._render(resource_gpu='1', resource_rdma='0')
        envs = self._container_env(wf_json, '%s-task' % self.NAME)
        self.assertNotIn('KFJ_TASK_RESOURCE_RDMA', envs)


if __name__ == '__main__':
    unittest.main()