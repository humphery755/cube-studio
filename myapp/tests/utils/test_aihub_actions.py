"""AIHub 一键操作：开发（notebook）/ 微调（pipeline）/ 部署 web / 卸载 / 卡片登记。

真实 dev 库：临时用户/项目/模板/应用行，用完清理；k8s 调用全部 mock（aihub_deploy 单测覆盖）。
"""
import json
import os
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf, db
from myapp.models.model_aihub import Aihub
from myapp.models.model_job import Images, Job_Template, Pipeline, Task
from myapp.models.model_notebook import Notebook
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser
from myapp.utils import aihub_actions


class AihubActionsTest(unittest.TestCase):

    def setUp(self):
        tag = uuid.uuid4().hex[:8]
        self.tag = tag
        self.app_name = 'aihub-test-' + tag
        self.image_name = 'aihub-test-image-' + tag
        self.jt_project_name = 'aihub-jt-proj-' + tag
        self.reg_tpl_name = 'model-register-' + tag
        self.deploy_tpl_name = 'deploy-service-' + tag
        self.username = 'aihub-test-' + tag

        self.user = MyUser(username=self.username, email='%s@example.com' % self.username, active=True,
                           first_name=self.username, last_name=self.username)
        db.session.add(self.user)
        db.session.commit()

        self.project = Project(name='aihub-proj-' + tag, describe='AIHub 测试项目', type='org', expand='{}')
        db.session.add(self.project)
        db.session.commit()
        db.session.add(Project_User(project_id=self.project.id, user_id=self.user.id, role='dev'))
        db.session.add(Project(name=self.jt_project_name, describe='模板项目', type='job-template', expand='{}'))
        db.session.commit()

        image = Images(name=self.image_name, describe='aihub 测试镜像', image_type='job-template')
        db.session.add(image)
        db.session.commit()
        self.image_id = image.id
        for name in (self.reg_tpl_name, self.deploy_tpl_name):
            db.session.add(Job_Template(name=name, describe=name, version='Release', images_id=self.image_id,
                                        entrypoint='python3 launcher.py', args='{}', expand='{}'))
        db.session.commit()

        self.aihub = Aihub(
            uuid=self.app_name + '-v1', name=self.app_name, label='测试应用', describe='测试应用描述',
            field='机器视觉', scenes='图像分类', type='dateset,notebook,train,inference,web',
            status='online', version='v20270101', pic='example.jpg', images=self.image_name,
            dataset='{}', notebook=json.dumps({'root': 'demo.ipynb'}),
            job_template=json.dumps({'args': {'--epochs': '3'}, 'inputs': [
                {'name': '--epochs', 'label': '轮数', 'type': 'str', 'default': '1'}]}),
            inference=json.dumps({'resource_gpu': '0', 'resource_cpu': '2', 'resource_memory': '4G'}),
            pre_train_model='{}', service='{}', hot=1, price=0,
            expand=json.dumps({'project': self.project.name}))
        db.session.add(self.aihub)
        db.session.commit()
        self.aihub_id = self.aihub.id

        self.conf_patch = mock.patch.dict(conf, {
            'AIHUB_JOB_TEMPLATE_PROJECT': self.jt_project_name,
            'AIHUB_MODEL_REGISTER_TEMPLATE': self.reg_tpl_name,
            'AIHUB_DEPLOY_TEMPLATE': self.deploy_tpl_name,
            'NOTEBOOK_NAMESPACE': 'jupyter',
            'PIPELINE_NAMESPACE': 'pipeline',
        })
        self.conf_patch.start()
        self.addCleanup(self.conf_patch.stop)

    def tearDown(self):
        db.session.rollback()
        app_name = self.app_name
        notebook = db.session.query(Notebook).filter_by(name='aihub-%s' % app_name).first()
        if notebook:
            db.session.delete(notebook)
        pipeline = db.session.query(Pipeline).filter_by(
            name='aihub-%s-%s' % (app_name, self.username)).first()
        if pipeline:
            db.session.query(Task).filter_by(pipeline_id=pipeline.id).delete(synchronize_session=False)
            db.session.delete(pipeline)
        db.session.query(Job_Template).filter(
            Job_Template.name.in_(['aihub-%s-dataset' % app_name, 'aihub-%s-train' % app_name,
                                   self.reg_tpl_name, self.deploy_tpl_name])).delete(synchronize_session=False)
        db.session.query(Aihub).filter_by(id=self.aihub_id).delete()
        db.session.query(Images).filter_by(id=self.image_id).delete()
        db.session.query(Project_User).filter_by(project_id=self.project.id).delete()
        db.session.query(Project).filter(Project.name.in_([self.project.name, self.jt_project_name])).delete(
            synchronize_session=False)
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': self.user.id})
        db.session.query(MyUser).filter(MyUser.id == self.user.id).delete()
        db.session.commit()

    def _aihub(self):
        return db.session.query(Aihub).filter_by(id=self.aihub_id).first()

    def test_create_notebook_from_aihub(self):
        notebook = aihub_actions.create_notebook(self._aihub(), self.user)
        self.assertEqual(notebook.name, 'aihub-%s' % self.app_name)
        self.assertEqual(notebook.images, self.image_name)
        self.assertEqual(notebook.project_id, self.project.id)
        self.assertEqual(json.loads(notebook.expand)['source'], 'aihub')
        self.assertEqual(json.loads(notebook.expand)['root'], 'demo.ipynb')
        # 幂等：再次创建复用同一行
        again = aihub_actions.create_notebook(self._aihub(), self.user)
        self.assertEqual(again.id, notebook.id)
        self.assertEqual(db.session.query(Notebook).filter_by(name=notebook.name).count(), 1)

    def test_create_notebook_requires_project_permission(self):
        outsider = MyUser(username=self.username + '-other', email='o@example.com', active=True,
                          first_name='o', last_name='o')
        db.session.add(outsider)
        db.session.commit()
        try:
            with self.assertRaises(PermissionError):
                aihub_actions.create_notebook(self._aihub(), outsider)
        finally:
            db.session.rollback()
            db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': outsider.id})
            db.session.query(MyUser).filter(MyUser.id == outsider.id).delete()
            db.session.commit()

    def test_create_notebook_rejects_placeholder_image(self):
        aihub = self._aihub()
        aihub.images = 'xx'
        with self.assertRaises(ValueError):
            aihub_actions.create_notebook(aihub, self.user)
        aihub.images = self.image_name

    def test_create_train_pipeline_chains_four_tasks(self):
        pipeline = aihub_actions.create_train_pipeline(self._aihub(), self.user)
        self.assertEqual(pipeline.name, 'aihub-%s-%s' % (self.app_name, self.username))
        tasks = db.session.query(Task).filter_by(pipeline_id=pipeline.id).order_by(Task.id).all()
        self.assertEqual([t.name for t in tasks], ['dataset', 'train', 'model-register', 'deploy-service'])
        self.assertEqual(tasks[0].job_template.name, 'aihub-%s-dataset' % self.app_name)
        self.assertEqual(tasks[1].job_template.name, 'aihub-%s-train' % self.app_name)
        self.assertEqual(tasks[2].job_template.name, self.reg_tpl_name)
        self.assertEqual(tasks[3].job_template.name, self.deploy_tpl_name)
        self.assertEqual(tasks[0].job_template.entrypoint, 'python app.py dataset')
        self.assertEqual(tasks[1].job_template.entrypoint, 'python app.py train')
        dag = json.loads(pipeline.dag_json)
        self.assertEqual(dag['dataset']['upstream'], [])
        self.assertEqual(dag['train']['upstream'], ['dataset'])
        self.assertEqual(dag['model-register']['upstream'], ['train'])
        self.assertEqual(dag['deploy-service']['upstream'], ['model-register'])

        train_args = json.loads(tasks[1].args)
        self.assertEqual(train_args['--save_dataset_dir'], '/mnt/{{creator}}/aihub/%s/dataset' % self.app_name)
        self.assertEqual(train_args['--save_model_dir'], '/mnt/{{creator}}/aihub/%s/model' % self.app_name)
        self.assertEqual(train_args['--epochs'], '3')
        train_schema = json.loads(tasks[1].job_template.args)
        self.assertIn('--epochs', train_schema['参数'])
        self.assertIn('--save_model_dir', train_schema['参数'])

        reg_args = json.loads(tasks[2].args)
        self.assertEqual(reg_args['--framework'], 'aihub')
        self.assertEqual(reg_args['--project_name'], self.project.name)
        deploy_args = json.loads(tasks[3].args)
        self.assertEqual(deploy_args['--images'], self.image_name)
        self.assertIn('python app.py web', deploy_args['--command'])
        self.assertEqual(deploy_args['--model_path'], '/mnt/{{creator}}/aihub/%s/model' % self.app_name)

    def test_create_train_pipeline_is_idempotent(self):
        first = aihub_actions.create_train_pipeline(self._aihub(), self.user)
        second = aihub_actions.create_train_pipeline(self._aihub(), self.user)
        self.assertEqual(first.id, second.id)
        self.assertEqual(db.session.query(Task).filter_by(pipeline_id=first.id).count(), 4)

    def test_create_train_pipeline_requires_registered_templates(self):
        with mock.patch.dict(conf, {'AIHUB_MODEL_REGISTER_TEMPLATE': 'missing-template-xyz'}):
            with self.assertRaises(RuntimeError) as ctx:
                aihub_actions.create_train_pipeline(self._aihub(), self.user)
            self.assertIn('missing-template-xyz', str(ctx.exception))

    def test_create_train_pipeline_requires_project_permission(self):
        outsider = MyUser(username=self.username + '-other', email='o@example.com', active=True,
                          first_name='o', last_name='o')
        db.session.add(outsider)
        db.session.commit()
        try:
            with self.assertRaises(PermissionError):
                aihub_actions.create_train_pipeline(self._aihub(), outsider)
        finally:
            db.session.rollback()
            db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': outsider.id})
            db.session.query(MyUser).filter(MyUser.id == outsider.id).delete()
            db.session.commit()

    def test_deploy_and_uninstall_update_expand_status(self):
        aihub = self._aihub()
        with mock.patch.object(aihub_actions.aihub_deploy, 'deploy_aihub',
                               return_value={'namespace': 'aihub', 'name': self.app_name,
                                             'host': '%s.service.local.com' % self.app_name}) as deploy:
            result = aihub_actions.deploy_web(aihub, self.user)
        self.assertEqual(result['host'], '%s.service.local.com' % self.app_name)
        deploy.assert_called_once()
        db.session.refresh(aihub)
        expand = json.loads(aihub.expand)
        self.assertEqual(expand['status'], 'online')
        self.assertEqual(expand['deploy_host'], '%s.service.local.com' % self.app_name)
        self.assertTrue(aihub.deployed)
        self.assertTrue(aihub.operable)

        with mock.patch.object(aihub_actions.aihub_deploy, 'uninstall_aihub', return_value={'name': self.app_name}) as uninstall:
            aihub_actions.uninstall_web(aihub, self.user)
        uninstall.assert_called_once()
        db.session.refresh(aihub)
        self.assertEqual(json.loads(aihub.expand)['status'], 'offline')
        self.assertFalse(aihub.deployed)

    def test_web_url(self):
        aihub = self._aihub()
        with self.assertRaises(ValueError):
            aihub_actions.web_url(aihub)
        aihub.doc = 'https://example.com/docs/app'
        self.assertEqual(aihub_actions.web_url(aihub), 'https://example.com/docs/app')
        aihub.doc = ''
        aihub.expand = json.dumps({'status': 'online'})
        self.assertEqual(aihub_actions.web_url(aihub), '/gradio/aihub/%s/' % self.app_name)
        aihub.expand = json.dumps({'project': self.project.name})

    def test_pod_search_url(self):
        with mock.patch.dict(conf, {'ENVIRONMENT': 'dev',
                                    'CLUSTERS': {'dev': {'NAME': 'dev2'}},
                                    'AIHUB_NAMESPACE': 'aihub'}):
            self.assertEqual(aihub_actions.pod_search_url(self.app_name),
                             '/k8s/web/search/dev2/aihub/%s' % self.app_name)

    def test_upsert_aihub_card_create_and_update(self):
        card = {
            'name': 'card-demo-' + self.tag, 'label': '卡片应用', 'describe': '卡片应用描述',
            'uuid': 'card-demo-%s-v1' % self.tag, 'field': '机器视觉', 'scenes': '图像分类',
            'type': 'dateset,notebook,train,inference,web', 'status': 'online', 'version': 'v20270101',
            'pic': 'example.jpg', 'images': self.image_name, 'hot': '5', 'price': '0',
            'dataset': {}, 'notebook': {}, 'train': {}, 'pre_train_model': {}, 'inference': {},
            'service': {}, 'doc': '', 'source': 'register',
        }
        try:
            created = aihub_actions.upsert_aihub_card(card)
            self.assertEqual(created.name, card['name'])
            self.assertEqual(created.hot, 5)
            self.assertEqual(created.price, 0)
            card['label'] = '卡片应用-更新'
            updated = aihub_actions.upsert_aihub_card(card)
            self.assertEqual(updated.id, created.id)
            self.assertEqual(updated.label, '卡片应用-更新')
        finally:
            db.session.query(Aihub).filter_by(uuid=card['uuid']).delete()
            db.session.commit()

    def test_upsert_aihub_card_requires_identity_fields(self):
        with self.assertRaises(ValueError):
            aihub_actions.upsert_aihub_card({'name': 'x', 'label': 'y', 'describe': 'z'})



import re as _re  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PATCH_PATH = os.path.join(REPO_ROOT, 'docs', 'superpowers', 'plans', 'patches', '2027-01-01-wp-e.json')


class SeedPatchTest(unittest.TestCase):
    """WP-E 种子补丁静态守卫：镜像 tag 与 build.sh 一致、参数与入口 argparse 对齐、去商业版/enterprise。"""

    @classmethod
    def setUpClass(cls):
        with open(PATCH_PATH, encoding='utf-8') as f:
            cls.patch = json.load(f)
        cls.templates = cls.patch['init-job-template']
        cls.aihub_cards = cls.patch['init-aihub']

    def _flags(self, path):
        source = open(os.path.join(REPO_ROOT, path), encoding='utf-8').read()
        return set(_re.findall(r"add_argument\('(--[a-z0-9_]+)'", source))

    def test_patch_top_level_keys(self):
        self.assertEqual(set(self.patch.keys()), {'init-job-template', 'init-aihub'})
        self.assertIsInstance(self.templates, dict)
        self.assertIsInstance(self.aihub_cards, list)

    def test_required_templates_present_and_clean(self):
        for name in ('aihub-register', 'aihub-inference', 'automl-train'):
            self.assertIn(name, self.templates)
            entry = self.templates[name]
            self.assertTrue(entry['force_update'])
            self.assertNotIn('商业版', entry['job_template_describe'])
            self.assertNotIn('enterprise', entry['job_template_expand'])
            self.assertEqual(entry['job_template_name'], name)
            self.assertTrue(os.path.isdir(os.path.join(REPO_ROOT, entry['gitpath'].lstrip('/'))))

    def test_image_matches_build_sh(self):
        mapping = {'aihub-register': 'job-template/job/aihub/build.sh',
                   'aihub-inference': 'job-template/job/aihub/build.sh',
                   'automl-train': 'job-template/job/automl/build.sh'}
        for name, build_sh in mapping.items():
            content = open(os.path.join(REPO_ROOT, build_sh), encoding='utf-8').read()
            self.assertIn(self.templates[name]['image_name'], content, name)

    def test_args_match_entrypoint_argparse(self):
        mapping = {'aihub-register': ('job-template/job/aihub/launcher.py', 'launcher.py'),
                   'aihub-inference': ('job-template/job/aihub/client.py', 'client.py'),
                   'automl-train': ('job-template/job/automl/launcher.py', 'launcher.py')}
        for name, (path, command_script) in mapping.items():
            entry = self.templates[name]
            self.assertIn(command_script, entry['job_template_command'])
            flags = self._flags(path)
            declared = set()
            for group in entry['job_template_args'].values():
                declared.update(group.keys())
            self.assertEqual(declared, flags, name)

    def test_aihub_patch_contains_app1_card(self):
        cards = {card['name']: card for card in self.aihub_cards}
        self.assertIn('app1', cards)
        info_path = os.path.join(REPO_ROOT, 'aihub', 'deep-learning', 'app1', 'info.json')
        with open(info_path, encoding='utf-8') as f:
            self.assertEqual(cards['app1'], json.load(f))
        self.assertEqual(cards['app1']['price'], '0')
        self.assertTrue(os.path.isfile(os.path.join(REPO_ROOT, 'aihub', 'deep-learning', 'app1', 'app.py')))

if __name__ == '__main__':
    unittest.main()
