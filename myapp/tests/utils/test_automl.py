"""自动学习（AutoML）平台胶水：场景模板 / 数据上传 / 训练-部署流水线 / 结果展示。

训练、调参、选模由 FLAML（MIT，job-template/job/automl 算子内）完成；平台侧只负责
场景模板、训练数据落盘、提交「训练 → 部署」流水线任务、读取 FLAML 产出的 metrics.json。
"""
import datetime
import json
import os
import shutil
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, conf, db
from myapp.models.model_automl import Automl
from myapp.models.model_job import Images, Job_Template, Pipeline, Task
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser
from myapp.utils import automl


class _TinyFile:
    """最小可上传文件桩：只需要 read 流式接口。"""

    def __init__(self, content, filename='data.csv'):
        self.stream = open(content, 'rb')
        self.filename = filename

    def close(self):
        self.stream.close()


class SceneTest(unittest.TestCase):

    def test_scenes_are_flaml_tasks(self):
        scenes = automl.scene_list()
        self.assertGreaterEqual(len(scenes), 2)
        for scene in scenes:
            self.assertIn(scene['task'], ('classification', 'regression'))
            self.assertTrue(scene['metric'])
            self.assertTrue(scene['estimator_list'])
            self.assertGreater(scene['time_budget'], 0)

    def test_unknown_scene_raises(self):
        with self.assertRaises(ValueError):
            automl.get_scene('no_such_scene')

    def test_validate_name(self):
        automl.validate_name('iris-demo')
        for bad in ('', 'Iris', 'a b', '-x', 'x' * 60, 'a/b'):
            with self.assertRaises(ValueError):
                automl.validate_name(bad)


class _FakeRecord:
    def __init__(self, **kwargs):
        self.id = kwargs.get('id', 1)
        self.name = kwargs.get('name', 'iris-demo')
        self.label = kwargs.get('label', '鸢尾花分类')
        self.scene = kwargs.get('scene', 'tabular_classification')
        self.dataset_path = kwargs.get('dataset_path', '/mnt/u/automl/iris-demo/data/iris.csv')
        self.label_column = kwargs.get('label_column', 'species')
        self.time_budget = kwargs.get('time_budget', 30)
        self.metric = kwargs.get('metric', '')
        self.model_path = kwargs.get('model_path', '/mnt/u/automl/iris-demo/model')
        self.project_id = kwargs.get('project_id', 1)
        self.project = kwargs.get('project', None)
        self.pipeline_id = kwargs.get('pipeline_id', None)
        self.expand = kwargs.get('expand', '{}')
        self.created_on = kwargs.get('created_on', datetime.datetime(2027, 1, 1))


class ArgsTest(unittest.TestCase):

    def test_build_train_args_cover_operator_argparse(self):
        args = automl.build_train_args(_FakeRecord())
        for key in ('--name', '--scene', '--train_data', '--label_column', '--model_dir',
                    '--metric', '--time_budget', '--estimator_list', '--seed'):
            self.assertIn(key, args, key)
        self.assertEqual(args['--metric'], 'accuracy')
        self.assertEqual(args['--time_budget'], '30')
        self.assertIn('lgbm', args['--estimator_list'])

    def test_build_deploy_args_cover_deploy_service(self):
        project = type('P', (), {'name': 'public'})()
        args = automl.build_deploy_args(_FakeRecord(project=project), project=project)
        self.assertEqual(args['--project_name'], 'public')
        self.assertEqual(args['--service_type'], 'serving')
        self.assertEqual(args['--model_path'], '/mnt/u/automl/iris-demo/model')
        self.assertEqual(args['--ports'], '80')
        self.assertIn('server.py', args['--command'])
        self.assertEqual(args['--images'], conf.get('AUTOML_IMAGE', 'ccr.ccs.tencentyun.com/cube-studio/automl:20270101'))
        self.assertEqual(args['--resource_cpu'], automl.get_scene('tabular_classification')['resource_cpu'])


class PipelineGlueTest(unittest.TestCase):
    """真实 dev 库：临时用户/项目/模板/automl 记录，用完清理。"""

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Automl.__table__])

    def setUp(self):
        tag = uuid.uuid4().hex[:8]
        self.username = 'automl-test-' + tag
        self.project_name = 'automl-proj-' + tag
        self.train_tpl_name = 'automl-train-' + tag
        self.deploy_tpl_name = 'deploy-service-' + tag
        self.image_name = 'automl-image-' + tag

        self.user = MyUser(username=self.username, email='%s@example.com' % self.username, active=True,
                           first_name=self.username, last_name=self.username)
        db.session.add(self.user)
        db.session.commit()

        self.project = Project(name=self.project_name, describe='自动学习测试项目', type='org', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        db.session.add(Project_User(project_id=self.project.id, user_id=self.user.id, role='dev'))
        db.session.commit()

        image = Images(name=self.image_name, describe='自动学习算子镜像', image_type='job-template')
        db.session.add(image)
        db.session.commit()
        self.image_id = image.id

        for tpl_name in (self.train_tpl_name, self.deploy_tpl_name):
            db.session.add(Job_Template(
                name=tpl_name, describe=tpl_name, version='Release', images_id=self.image_id,
                entrypoint='python3 launcher.py', args='{}', expand='{}'))
        db.session.commit()

        self.record = Automl(
            name='iris-demo-' + tag, label='鸢尾花分类', scene='tabular_classification',
            project_id=self.project.id, user_id=self.user.id,
            dataset_path='/mnt/%s/automl/iris-demo-%s/data/iris.csv' % (self.username, tag),
            label_column='species', time_budget=30, status='created', expand='{}')
        db.session.add(self.record)
        db.session.commit()

    def tearDown(self):
        db.session.rollback()
        record = db.session.query(Automl).filter_by(id=self.record.id).first()
        pipeline_id = record.pipeline_id if record else None
        if pipeline_id:
            db.session.query(Task).filter_by(pipeline_id=pipeline_id).delete()
            db.session.query(Pipeline).filter_by(id=pipeline_id).delete()
        db.session.query(Automl).filter_by(id=self.record.id).delete()
        db.session.query(Job_Template).filter(
            Job_Template.name.in_([self.train_tpl_name, self.deploy_tpl_name])).delete(synchronize_session=False)
        db.session.query(Images).filter_by(id=self.image_id).delete()
        db.session.query(Project_User).filter_by(project_id=self.project.id).delete()
        db.session.query(Project).filter_by(id=self.project.id).delete()
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': self.user.id})
        db.session.query(MyUser).filter(MyUser.id == self.user.id).delete()
        db.session.commit()

    def _patch_conf(self):
        return mock.patch.dict(conf, {
            'AUTOML_TRAIN_TEMPLATE': self.train_tpl_name,
            'AUTOML_DEPLOY_TEMPLATE': self.deploy_tpl_name,
        })

    def test_create_pipeline_chains_train_then_deploy(self):
        with self._patch_conf():
            pipeline = automl.create_pipeline(self.record, self.user)
        self.assertEqual(pipeline.name, 'automl-%s-%s' % (self.record.name, self.username))
        tasks = db.session.query(Task).filter_by(pipeline_id=pipeline.id).order_by(Task.id).all()
        self.assertEqual([t.name for t in tasks], ['train', 'deploy'])
        self.assertEqual(tasks[0].job_template.name, self.train_tpl_name)
        self.assertEqual(tasks[1].job_template.name, self.deploy_tpl_name)
        dag = json.loads(pipeline.dag_json)
        self.assertEqual(dag['train']['upstream'], [])
        self.assertEqual(dag['deploy']['upstream'], ['train'])
        self.assertEqual(json.loads(tasks[0].args)['--scene'], 'tabular_classification')
        self.assertIn('$model_path', json.loads(tasks[1].args)['--command'])
        self.assertEqual(self.record.pipeline_id, pipeline.id)
        self.assertEqual(self.record.status, 'submitted')
        self.assertTrue(self.record.model_path)

    def test_create_pipeline_requires_project_permission(self):
        outsider = MyUser(username=self.username + '-other', email='o@example.com', active=True,
                          first_name='o', last_name='o')
        db.session.add(outsider)
        db.session.commit()
        try:
            with self._patch_conf():
                with self.assertRaises(PermissionError):
                    automl.create_pipeline(self.record, outsider)
        finally:
            db.session.rollback()
            db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': outsider.id})
            db.session.query(MyUser).filter(MyUser.id == outsider.id).delete()
            db.session.commit()

    def test_create_pipeline_requires_dataset_and_label(self):
        record = _FakeRecord(name=self.record.name, project=self.project)
        record.id = self.record.id
        record.dataset_path = ''
        with self._patch_conf():
            with self.assertRaises(ValueError):
                automl.create_pipeline(record, self.user)
        record.dataset_path = '/mnt/u/data.csv'
        record.label_column = ''
        with self._patch_conf():
            with self.assertRaises(ValueError):
                automl.create_pipeline(record, self.user)

    def test_upload_data_writes_workspace_and_updates_record(self):
        tmp_csv = os.path.join(app.root_path, 'static', 'mnt', self.username, 'src.csv')
        os.makedirs(os.path.dirname(tmp_csv), exist_ok=True)
        with open(tmp_csv, 'w', encoding='utf-8') as f:
            f.write('a,b,species\n1,2,setosa\n3,4,virginica\n')
        upload = _TinyFile(tmp_csv, 'flower.CSV')
        try:
            virtual = automl.upload_data(self.record, upload)
        finally:
            upload.close()
            shutil.rmtree(os.path.join(app.root_path, 'static', 'mnt', self.username), ignore_errors=True)
        self.assertTrue(virtual.startswith('/mnt/%s/automl/%s/' % (self.username, self.record.name)))
        self.assertEqual(self.record.dataset_path, virtual)
        self.assertEqual(self.record.status, 'data_uploaded')

    def test_upload_data_rejects_non_table_suffix(self):
        bad = _TinyFile(os.path.join(app.root_path, 'config.py'), 'shell.sh')
        try:
            with self.assertRaises(ValueError):
                automl.upload_data(self.record, bad)
        finally:
            bad.close()

    def test_read_metrics(self):
        self.record.model_path = automl.default_model_dir(self.record)
        virtual_dir = self.record.model_path
        local_dir = os.path.join(app.root_path, 'static', virtual_dir.lstrip('/'))
        os.makedirs(local_dir, exist_ok=True)
        with open(os.path.join(local_dir, 'metrics.json'), 'w', encoding='utf-8') as f:
            json.dump({'best_estimator': 'lgbm', 'best_loss': 0.03}, f)
        try:
            metrics = automl.read_metrics(self.record)
        finally:
            shutil.rmtree(os.path.join(app.root_path, 'static', 'mnt', self.username), ignore_errors=True)
        self.assertEqual(metrics['best_estimator'], 'lgbm')

    def test_read_metrics_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            automl.read_metrics(self.record)



class AutomlViewTest(unittest.TestCase):
    """视图路由与端点（/automl_modelview/api）。"""

    @classmethod
    def setUpClass(cls):
        import myapp.views.view_automl as view_mod  # 导入即注册 API
        cls.view_mod = view_mod
        cls.view = next(v for v in app.appbuilder.baseviews
                        if getattr(v, 'route_base', '') == '/automl_modelview/api')

    def test_routes_registered(self):
        rules = {r.rule for r in app.url_map.iter_rules()}
        for path in ('/automl_modelview/api/', '/automl_modelview/api/scenes',
                     '/automl_modelview/api/upload_data/<int:automl_id>',
                     '/automl_modelview/api/train/<int:automl_id>',
                     '/automl_modelview/api/result/<int:automl_id>'):
            self.assertIn(path, rules)

    def test_scenes_endpoint(self):
        with app.test_request_context('/automl_modelview/api/scenes'):
            response = self.view.scenes()
        body = response.get_json()
        self.assertEqual(body['status'], 0)
        self.assertIn('tabular_classification', [x['value'] for x in body['result']])

    def test_train_endpoint_reports_missing_record(self):
        with app.test_request_context('/automl_modelview/api/train/999999'):
            with mock.patch.object(self.view, '_get_record', return_value=None):
                response, code = self.view.train(999999)
        self.assertEqual(code, 404)
        self.assertEqual(response.get_json()['status'], 1)

    def test_train_endpoint_submits_pipeline(self):
        from flask import g
        user = type('U', (), {'id': 1, 'is_admin': lambda self: True})()
        record = _FakeRecord()
        fake_pipeline = type('P', (), {'id': 12})()
        with app.test_request_context('/automl_modelview/api/train/1'):
            g.user = user
            with mock.patch.object(self.view, '_get_record', return_value=record), \
                    mock.patch.object(self.view_mod.automl, 'create_pipeline', return_value=fake_pipeline) as create:
                response = self.view.train(1)
        self.assertEqual(response.get_json()['result']['pipeline_id'], 12)
        self.assertEqual(response.get_json()['result']['redirect_url'], '/pipeline_modelview/api/web/12')
        self.assertEqual(create.call_args[0][1], user)

    def test_result_endpoint_without_metrics_is_business_state(self):
        record = _FakeRecord()
        with app.test_request_context('/automl_modelview/api/result/1'):
            with mock.patch.object(self.view, '_get_record', return_value=record), \
                    mock.patch.object(self.view_mod.automl, 'pipeline_status', return_value='submitted'), \
                    mock.patch.object(self.view_mod.automl, 'read_metrics', side_effect=FileNotFoundError('训练尚未产出结果')):
                response = self.view.result(1)
        body = response.get_json()
        self.assertEqual(body['status'], 0)
        self.assertIsNone(body['result']['metrics'])
        self.assertIn('训练尚未产出结果', body['result']['message'])

if __name__ == '__main__':
    unittest.main()
