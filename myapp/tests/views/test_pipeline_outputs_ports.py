"""S7/S4 pipeline 产出端测试：task.outputs→Argo artifacts 接线与 HostNetwork 端口分配。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_pipeline_outputs_ports.py'
"""
import hashlib
import json as _json
import os
import sys
import time
import unittest

from sqlalchemy import text

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.views.view_pipeline import build_output_artifacts


class BuildOutputArtifactsTest(unittest.TestCase):
    """task.outputs 声明 → Argo outputs.artifacts；非法声明快速失败。"""

    def test_declared_outputs_become_artifacts(self):
        arts = build_output_artifacts('{"metric": "/metric.json"}', 'demo-task')
        self.assertEqual(arts, [{'name': 'metric', 'path': '/metric.json'}])

    def test_empty_outputs_yield_no_artifacts(self):
        self.assertEqual(build_output_artifacts('', 'demo-task'), [])
        self.assertEqual(build_output_artifacts(None, 'demo-task'), [])
        self.assertEqual(build_output_artifacts('{}', 'demo-task'), [])

    def test_non_dict_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('[1,2]', 'demo-task')

    def test_non_str_path_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('{"m": 123}', 'demo-task')

    def test_empty_path_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('{"m": ""}', 'demo-task')

    def test_invalid_json_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('not-json', 'demo-task')


def _base_port(workflow_name, task_name):
    return 40000 + 2 * (int(hashlib.sha256(('%s-%s' % (workflow_name, task_name)).encode()).hexdigest(), 16) % 1000)


class AllocHostPortsTest(unittest.TestCase):
    """HostNetwork 端口分配：哈希基 + 冲突显式报错（S4）。"""

    def test_ports_derived_from_name_hash(self):
        from myapp.views.view_pipeline import alloc_host_ports
        base = _base_port('wf', 'task-a')
        p1, p2 = alloc_host_ports('wf', 'task-a', set())
        self.assertEqual((p1, p2), (base + 1, base + 2))

    def test_conflict_raises(self):
        from myapp.views.view_pipeline import alloc_host_ports
        base = _base_port('wf', 'task-a')
        with self.assertRaisesRegex(RuntimeError, '端口分配冲突'):
            alloc_host_ports('wf', 'task-a', {base + 1, base + 2})


class ContainerTemplateIntegrationTest(unittest.TestCase):
    """真实 DB 行跑 dag_to_pipeline：HostNetwork 开关控制 ports/env，outputs 进 artifacts。

    建 Pipeline + Task + Job_Template（expand 可控）真实行，渲染 workflow json 后断言容器模板。
    """

    NAME = 'sa-s4-check-%d' % time.time()

    def _render(self, expand):
        from myapp import app, db
        from myapp.models.model_job import Pipeline, Task, Job_Template, Images
        from myapp.models.model_team import Project
        from myapp.views import view_pipeline
        project = db.session.query(Project).first()
        image = db.session.query(Images).first()
        admin_id = db.session.execute(text('select id from ab_user where username=:u'), {'u': 'admin'}).scalar()
        assert image, '库中无镜像行，无法构造模板'
        pipeline = db.session.query(Pipeline).filter_by(name=self.NAME).first()
        if pipeline is None:
            jt = Job_Template(name='%s-jt' % self.NAME, describe='sa s4 集成',
                              images_id=image.id, expand=_json.dumps(expand),
                              workdir='', entrypoint='echo', args='{}')
            pipeline = Pipeline(name=self.NAME, describe='sa s4 集成', project_id=project.id,
                                dag_json='{"%s-task": {"task_id": "1"}}' % self.NAME,
                                expand='[]', parameter='{}', created_by_fk=admin_id)
            db.session.add(jt)
            db.session.add(pipeline)
            db.session.commit()
            task = Task(name='%s-task' % self.NAME, label='sa-s4', job_template_id=jt.id,
                        pipeline_id=pipeline.id, args='{}',
                        outputs='{"metric": "/metric.json"}')
            db.session.add(task)
            db.session.commit()
        else:
            db.session.query(Job_Template).filter(Job_Template.name == '%s-jt' % self.NAME).update(
                {'expand': _json.dumps(expand)})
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

    def _container_template(self, wf_json, task_name):
        for t in wf_json['spec']['templates']:
            if t.get('name', '').startswith(task_name) and 'container' in t:
                return t
        raise AssertionError('未找到任务 %s 的容器模板: %s' % (task_name, [t.get('name') for t in wf_json['spec']['templates']]))

    def test_hostnetwork_true_injects_ports_env_and_artifacts(self):
        wf_json = self._render({'HostNetwork': True})
        tpl = self._container_template(wf_json, '%s-task' % self.NAME)
        ports = tpl['container']['ports']
        self.assertEqual(len(ports), 2)
        for p in ports:
            self.assertEqual(p['containerPort'], p['hostPort'])
        envs = {e['name']: e.get('value') for e in tpl['container']['env'] if 'value' in e}
        self.assertIn('PORT1', envs)
        self.assertIn('PORT2', envs)
        self.assertEqual(int(envs['PORT2']), int(envs['PORT1']) + 1)
        self.assertEqual(tpl['outputs']['artifacts'], [{'name': 'metric', 'path': '/metric.json'}])
        self.assertEqual(int(ports[0]['hostPort']), int(envs['PORT1']))

    def test_hostnetwork_absent_keeps_ports_empty(self):
        wf_json = self._render({})
        tpl = self._container_template(wf_json, '%s-task' % self.NAME)
        self.assertEqual(tpl['container']['ports'], [])
        envs = {e['name'] for e in tpl['container']['env']}
        self.assertNotIn('PORT1', envs)
        # outputs 声明与 HostNetwork 无关，仍接线
        self.assertEqual(tpl['outputs']['artifacts'], [{'name': 'metric', 'path': '/metric.json'}])

    def test_concurrent_renders_get_different_ports(self):
        """F5：同流水线并发实例（每次渲染）各得不同 hostPort 对——种子掺渲染唯一量，同节点不互斥。"""
        port_sets = set()
        for _ in range(2):
            wf_json = self._render({'HostNetwork': True})
            tpl = self._container_template(wf_json, '%s-task' % self.NAME)
            envs = {e['name']: e.get('value') for e in tpl['container']['env'] if 'value' in e}
            port_sets.add(int(envs['PORT1']))
        self.assertEqual(len(port_sets), 2, '两次渲染应分得不同端口: %s' % port_sets)


if __name__ == '__main__':
    unittest.main()
