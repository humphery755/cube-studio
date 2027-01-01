"""WP-K 标注平台平台侧管理测试：项目 CRUD 代理与项目组权限、成员角色、任务分配、
审核与质量统计、状态管理、webhook 接收与 LS 能力代理。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_labelstudio_manage.py'
"""
import datetime
import os
import random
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

from myapp import app, appbuilder, conf, db
from myapp.models.model_label_studio import (
    LabelAssignment, LabelProject, LabelQuality, LabelReview, recalculate_quality)
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser
from myapp.utils import label_studio_client as ls_client
from myapp.views import view_labelstudio


def _view():
    return next(v for v in appbuilder.baseviews if isinstance(v, view_labelstudio.Labelstudio_ModelView))


def _make_user(tag):
    username = 'lst-%s-%s' % (tag, uuid.uuid4().hex[:6])
    user = MyUser(username=username, email='%s@example.com' % username, active=True,
                  first_name=username, last_name=username, balance='{}')
    db.session.add(user)
    db.session.commit()
    return user.id


def _delete_user(user_id):
    db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user_id})
    db.session.query(MyUser).filter(MyUser.id == user_id).delete()
    db.session.commit()


class _Fixture(unittest.TestCase):
    """每个用例独立：一名 admin、项目组成员 annotator/reviewer、非成员 outsider、平台项目组与 LS 项目绑定。

    注意：test_request_context 退出会触发 flask-sqlalchemy 的 session.remove()，ORM 实例随之脱离会话；
    因此夹具与断言之间只传主键 id，需要 ORM 对象时按 id 重新查询。
    """

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[
            LabelProject.__table__, LabelAssignment.__table__, LabelReview.__table__, LabelQuality.__table__])
        admin = db.session.query(MyUser).filter_by(username='admin').first()
        if admin is None:
            raise RuntimeError('dev 库缺少 admin 用户，无法运行标注平台管理测试')
        cls.admin_id = admin.id

    def setUp(self):
        self.view = _view()
        self.ls_project_id = random.randint(10 ** 7, 9 * 10 ** 7)
        self.annotator_id = _make_user('annotator')
        self.reviewer_id = _make_user('reviewer')
        self.outsider_id = _make_user('outsider')
        group = Project(name='lst-group-%s' % uuid.uuid4().hex[:8], describe='wp-k', type='org', expand='{}')
        db.session.add(group)
        db.session.commit()
        self.group_id = group.id
        db.session.add(Project_User(project_id=self.group_id, user_id=self.annotator_id, role='dev'))
        db.session.add(Project_User(project_id=self.group_id, user_id=self.reviewer_id, role='creator'))
        db.session.add(LabelProject(ls_project_id=self.ls_project_id, project_id=self.group_id,
                                    title='测试标注项目', status='annotating'))
        db.session.commit()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        db.session.rollback()
        for model in (LabelQuality, LabelReview, LabelAssignment):
            db.session.query(model).filter(model.ls_project_id == self.ls_project_id).delete()
        db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).delete()
        db.session.query(Project_User).filter_by(project_id=self.group_id).delete()
        db.session.query(Project).filter_by(id=self.group_id).delete()
        db.session.commit()
        for user_id in (self.annotator_id, self.reviewer_id, self.outsider_id):
            _delete_user(user_id)

    def _call(self, method_name, user_id, path='/x', method='GET', json_body=None, query_string=None, **kwargs):
        with app.test_request_context(path, method=method, json=json_body, query_string=query_string):
            g.user = db.session.query(MyUser).filter_by(id=user_id).first()
            resp = getattr(self.view, method_name)(**kwargs)
            status = resp.status_code
            payload = resp.get_json()
        return status, payload

    # 常用桩：LS 客户端
    def _client(self, **attrs):
        client = mock.Mock()
        for name, value in attrs.items():
            getattr(client, name).return_value = value
        return client

    def _patch_client(self, client):
        return mock.patch.object(view_labelstudio, 'LabelStudioClient', return_value=client)

    def _seed_assignment(self, task_id, assignee_id=None, status='assigned'):
        row = LabelAssignment(ls_project_id=self.ls_project_id, ls_task_id=task_id,
                              assignee_id=assignee_id or self.annotator_id, status=status)
        db.session.add(row)
        db.session.commit()
        return row.id

    def _seed_review(self, task_id, assignee_id=None, reviewer_id=None, decision='approved', score=80.0):
        row = LabelReview(ls_project_id=self.ls_project_id, ls_task_id=task_id,
                          assignee_id=assignee_id or self.annotator_id,
                          reviewer_id=reviewer_id or self.reviewer_id,
                          decision=decision, score=score, comment='')
        db.session.add(row)
        db.session.commit()
        return row.id


class LabelQualityModelTest(unittest.TestCase):
    def test_quality_score_zero_without_reviews(self):
        self.assertEqual(LabelQuality(approved_count=0, rejected_count=0, avg_score=0).quality_score, 0.0)

    def test_quality_score_is_pass_rate_times_avg_score(self):
        row = LabelQuality(approved_count=1, rejected_count=1, avg_score=60.0)
        self.assertEqual(row.quality_score, 30.0)

    def test_invalid_expand_raises(self):
        with self.assertRaises(ValueError):
            _ = LabelProject(ls_project_id=1, expand='not-json').expand_dict


class ProjectProxyTest(_Fixture):

    def test_list_projects_filters_by_group_membership(self):
        other_ls_id = self.ls_project_id + 1
        ls_items = [
            {'id': self.ls_project_id, 'title': '本组项目', 'task_number': 3, 'finished_task_number': 1},
            {'id': other_ls_id, 'title': '他组项目', 'workspace': str(self.group_id + 1000000)},
        ]
        client = self._client(list_projects={'count': 2, 'next': None, 'results': ls_items})
        with self._patch_client(client):
            code, payload = self._call('ls_projects', self.annotator_id)
        self.assertEqual(code, 200)
        data = payload['result']['data']
        self.assertEqual([item['id'] for item in data], [self.ls_project_id])
        self.assertEqual(payload['result']['count'], 1)
        self.assertEqual(data[0]['platform_project_id'], self.group_id)
        self.assertEqual(data[0]['status'], 'annotating')

    def test_list_projects_admin_sees_unbound(self):
        ls_items = [{'id': self.ls_project_id, 'title': '已绑定'},
                    {'id': self.ls_project_id + 1, 'title': '未绑定'}]
        client = self._client(list_projects={'count': 2, 'next': None, 'results': ls_items})
        with self._patch_client(client):
            code, payload = self._call('ls_projects', self.admin_id)
        self.assertEqual(code, 200)
        self.assertEqual(payload['result']['count'], 2)
        unbound = [item for item in payload['result']['data'] if item['id'] == self.ls_project_id + 1][0]
        self.assertIsNone(unbound['platform_project_id'])

    def test_create_project_creates_ls_project_and_binding(self):
        new_ls_id = self.ls_project_id + 2
        client = self._client(create_project={'id': new_ls_id, 'title': '新项目'})
        try:
            with self._patch_client(client):
                code, payload = self._call(
                    'create_ls_project', self.annotator_id, method='POST',
                    json_body={'title': '新项目', 'description': 'd', 'project_id': self.group_id,
                               'label_config': '<View><Text name="t" value="$t"/></View>'})
            self.assertEqual(code, 200)
            client.create_project.assert_called_once_with(
                '新项目', description='d', label_config='<View><Text name="t" value="$t"/></View>')
            binding = db.session.query(LabelProject).filter_by(ls_project_id=new_ls_id).first()
            self.assertIsNotNone(binding)
            self.assertEqual(binding.project_id, self.group_id)
            self.assertEqual(binding.status, 'annotating')
            self.assertEqual(payload['result']['platform_project_id'], self.group_id)
            self.assertEqual(payload['result']['id'], new_ls_id)
        finally:
            db.session.query(LabelProject).filter_by(ls_project_id=new_ls_id).delete()
            db.session.commit()

    def test_create_project_non_member_403(self):
        other_group = Project(name='lst-other-%s' % uuid.uuid4().hex[:8], describe='x', type='org', expand='{}')
        db.session.add(other_group)
        db.session.commit()
        try:
            client = self._client()
            with self._patch_client(client):
                code, _ = self._call('create_ls_project', self.annotator_id, method='POST',
                                     json_body={'title': 'x', 'project_id': other_group.id})
            self.assertEqual(code, 403)
            client.create_project.assert_not_called()
        finally:
            db.session.query(Project).filter_by(id=other_group.id).delete()
            db.session.commit()

    def test_create_project_requires_title_and_project_id(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('create_ls_project', self.admin_id, method='POST',
                                 json_body={'project_id': self.group_id})
            self.assertEqual(code, 400)
            code, _ = self._call('create_ls_project', self.admin_id, method='POST', json_body={'title': 'x'})
            self.assertEqual(code, 400)
        client.create_project.assert_not_called()

    def test_workspace_fallback_grants_access_and_binds(self):
        ls_id = self.ls_project_id + 3
        client = self._client(get_project={'id': ls_id, 'title': 'workspace 绑定项目',
                                           'workspace': str(self.group_id)})
        try:
            with self._patch_client(client):
                code, payload = self._call('ls_project_detail', self.annotator_id, ls_project_id=ls_id)
            self.assertEqual(code, 200)
            self.assertEqual(payload['result']['platform_project_id'], self.group_id)
            binding = db.session.query(LabelProject).filter_by(ls_project_id=ls_id).first()
            self.assertIsNotNone(binding)
            self.assertEqual(binding.project_id, self.group_id)
        finally:
            db.session.query(LabelProject).filter_by(ls_project_id=ls_id).delete()
            db.session.commit()

    def test_unbound_project_403(self):
        ls_id = self.ls_project_id + 4
        client = self._client(get_project={'id': ls_id, 'title': '无归属'})
        with self._patch_client(client):
            code, _ = self._call('ls_project_detail', self.annotator_id, ls_project_id=ls_id)
        self.assertEqual(code, 403)

    def test_non_member_403_without_calling_ls(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('ls_project_detail', self.outsider_id, ls_project_id=self.ls_project_id)
        self.assertEqual(code, 403)
        client.get_project.assert_not_called()

    def test_member_detail_returns_ls_data_and_platform_status(self):
        client = self._client(get_project={'id': self.ls_project_id, 'title': 'LS 标题', 'state': 'IN_PROGRESS'})
        with self._patch_client(client):
            code, payload = self._call('ls_project_detail', self.annotator_id, ls_project_id=self.ls_project_id)
        self.assertEqual(code, 200)
        self.assertEqual(payload['result']['id'], self.ls_project_id)
        self.assertEqual(payload['result']['platform_project_id'], self.group_id)
        self.assertEqual(payload['result']['platform_status'], 'annotating')

    def test_update_project_proxies_and_syncs_title(self):
        client = self._client(update_project={'id': self.ls_project_id, 'title': '改名'})
        with self._patch_client(client):
            code, _ = self._call('update_ls_project', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='PATCH', json_body={'title': '改名', 'description': '描述'})
        self.assertEqual(code, 200)
        client.update_project.assert_called_once_with(self.ls_project_id, title='改名', description='描述')
        db.session.expire_all()
        self.assertEqual(db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one().title, '改名')

    def test_update_project_unknown_field_rejected(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('update_ls_project', self.admin_id, ls_project_id=self.ls_project_id,
                                 method='PATCH', json_body={'workspace': 'x'})
        self.assertEqual(code, 400)
        client.update_project.assert_not_called()

    def test_rebind_platform_group_requires_membership(self):
        group2 = Project(name='lst-group2-%s' % uuid.uuid4().hex[:8], describe='x', type='org', expand='{}')
        db.session.add(group2)
        db.session.commit()
        group2_id = group2.id
        try:
            client = self._client(update_project={'id': self.ls_project_id})
            # annotator 不在 group2 → 403
            with self._patch_client(client):
                code, _ = self._call('update_ls_project', self.annotator_id, ls_project_id=self.ls_project_id,
                                     method='PATCH', json_body={'platform_project_id': group2_id})
            self.assertEqual(code, 403)
            db.session.add(Project_User(project_id=group2_id, user_id=self.annotator_id, role='creator'))
            db.session.commit()
            with self._patch_client(client):
                code, _ = self._call('update_ls_project', self.annotator_id, ls_project_id=self.ls_project_id,
                                     method='PATCH', json_body={'platform_project_id': group2_id})
            self.assertEqual(code, 200)
            db.session.expire_all()
            binding = db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one()
            self.assertEqual(binding.project_id, group2_id)
        finally:
            db.session.rollback()
            db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).update(
                {'project_id': self.group_id})
            db.session.query(Project_User).filter_by(project_id=group2_id).delete()
            db.session.query(Project).filter_by(id=group2_id).delete()
            db.session.commit()

    def test_delete_project_removes_ls_and_platform_rows(self):
        self._seed_assignment(500, status='submitted')
        self._seed_review(500)
        recalculate_quality(self.ls_project_id)
        db.session.commit()
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('delete_ls_project', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='DELETE')
        self.assertEqual(code, 200)
        client.delete_project.assert_called_once_with(self.ls_project_id)
        self.assertIsNone(db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).first())
        self.assertEqual(db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).count(), 0)
        self.assertEqual(db.session.query(LabelReview).filter_by(ls_project_id=self.ls_project_id).count(), 0)
        self.assertEqual(db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id).count(), 0)

    def test_set_status_syncs_ls_and_platform(self):
        client = self._client(set_project_status={'id': self.ls_project_id, 'is_published': False})
        with self._patch_client(client):
            code, payload = self._call('set_ls_project_status', self.annotator_id, ls_project_id=self.ls_project_id,
                                       method='POST', json_body={'status': 'paused'})
        self.assertEqual(code, 200)
        client.set_project_status.assert_called_once_with(self.ls_project_id, 'paused')
        db.session.expire_all()
        self.assertEqual(db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one().status,
                         'paused')
        self.assertEqual(payload['result']['status'], 'paused')

    def test_set_status_invalid_value_400(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('set_ls_project_status', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={'status': 'archived'})
        self.assertEqual(code, 400)
        client.set_project_status.assert_not_called()

    def test_set_status_ls_failure_502_keeps_platform_status(self):
        client = self._client()
        client.set_project_status.side_effect = ls_client.LabelStudioUnavailableError('down')
        with self._patch_client(client):
            code, _ = self._call('set_ls_project_status', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={'status': 'completed'})
        self.assertEqual(code, 502)
        db.session.expire_all()
        self.assertEqual(db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one().status,
                         'annotating')

    def test_fab_list_only_shows_member_projects(self):
        with app.test_request_context('/labelstudio_modelview/api/', method='GET'):
            g.user = db.session.query(MyUser).filter_by(id=self.annotator_id).first()
            resp = self.view.get_list()
            payload = resp.get_json()
        ids = [row['ls_project_id'] for row in payload['result']['data']]
        self.assertIn(self.ls_project_id, ids)
        with app.test_request_context('/labelstudio_modelview/api/', method='GET'):
            g.user = db.session.query(MyUser).filter_by(id=self.outsider_id).first()
            resp = self.view.get_list()
            payload = resp.get_json()
        self.assertEqual(payload['result']['count'], 0)


class TaskProxyTest(_Fixture):

    def test_list_tasks_proxies_ls(self):
        payload = {'count': 1, 'results': [{'id': 11, 'project': self.ls_project_id}]}
        client = self._client(list_tasks=payload)
        with self._patch_client(client):
            code, body = self._call('ls_project_tasks', self.annotator_id, ls_project_id=self.ls_project_id,
                                    query_string='page=1&page_size=50')
        self.assertEqual(code, 200)
        client.list_tasks.assert_called_once_with(self.ls_project_id, page=1, page_size=50)
        self.assertEqual(body['result'], payload)

    def test_import_tasks_proxies_ls(self):
        client = self._client(import_tasks={'task_count': 1, 'task_ids': [11]})
        with self._patch_client(client):
            code, body = self._call('import_ls_tasks', self.annotator_id, ls_project_id=self.ls_project_id,
                                    method='POST', json_body={'tasks': [{'data': {'text': 'a'}}]})
        self.assertEqual(code, 200)
        client.import_tasks.assert_called_once_with(self.ls_project_id, [{'data': {'text': 'a'}}])
        self.assertEqual(body['result']['task_ids'], [11])

    def test_import_tasks_missing_tasks_400(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('import_ls_tasks', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={})
        self.assertEqual(code, 400)
        client.import_tasks.assert_not_called()

    def test_task_agreement_uses_ls_endpoint(self):
        client = self._client(task_agreement={'total_annotations': 2, 'distributions': {}})
        with self._patch_client(client):
            code, body = self._call('ls_task_agreement', self.annotator_id, ls_project_id=self.ls_project_id,
                                    ls_task_id=11)
        self.assertEqual(code, 200)
        client.task_agreement.assert_called_once_with(11)
        self.assertEqual(body['result']['total_annotations'], 2)

    def test_task_agreement_non_member_403(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('ls_task_agreement', self.outsider_id, ls_project_id=self.ls_project_id,
                                 ls_task_id=11)
        self.assertEqual(code, 403)
        client.task_agreement.assert_not_called()

    def test_export_project_returns_content(self):
        client = self._client()
        client.export_project.return_value = b'[{"id": 11}]'
        with self._patch_client(client):
            with app.test_request_context('/labelstudio_modelview/api/projects/%d/export' % self.ls_project_id,
                                          query_string='export_type=CSV&download_all_tasks=false'):
                g.user = db.session.query(MyUser).filter_by(id=self.annotator_id).first()
                resp = self.view.export_ls_project(ls_project_id=self.ls_project_id)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_data(), b'[{"id": 11}]')
        client.export_project.assert_called_once_with(self.ls_project_id, export_type='CSV', download_all_tasks=False)

    def test_export_ls_down_returns_502(self):
        client = self._client()
        client.export_project.side_effect = ls_client.LabelStudioUnavailableError('down')
        with self._patch_client(client):
            code, body = self._call('export_ls_project', self.annotator_id, ls_project_id=self.ls_project_id)
        self.assertEqual(code, 502)
        self.assertIn('down', body['message'])

    def test_project_members_proxy_and_permission(self):
        client = self._client(list_project_members=[{'id': 3, 'user': 2}], add_project_member={'id': 3},
                              remove_project_member={})
        with self._patch_client(client):
            code, body = self._call('list_members', self.annotator_id, ls_project_id=self.ls_project_id)
            self.assertEqual(code, 200)
            self.assertEqual(body['result'], [{'id': 3, 'user': 2}])
            code, _ = self._call('add_member', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={'user_id': 2})
            self.assertEqual(code, 200)
            client.add_project_member.assert_called_once_with(self.ls_project_id, 2)
            code, _ = self._call('remove_member', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='DELETE', member_pk=3)
            self.assertEqual(code, 200)
            client.remove_project_member.assert_called_once_with(self.ls_project_id, 3)
            code, _ = self._call('list_members', self.outsider_id, ls_project_id=self.ls_project_id)
            self.assertEqual(code, 403)
            code, _ = self._call('add_member', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={})
            self.assertEqual(code, 400)

    def test_org_members_admin_only(self):
        client = self._client(list_org_members=[{'user': 1}], add_org_member={'user': 2},
                              set_org_member_role={'user': 2, 'role': 'admin'})
        with self._patch_client(client):
            code, _ = self._call('list_org_members', self.annotator_id, org_id=1)
            self.assertEqual(code, 403)
            code, body = self._call('list_org_members', self.admin_id, org_id=1)
            self.assertEqual(code, 200)
            self.assertEqual(body['result'], [{'user': 1}])
            code, _ = self._call('add_org_member', self.admin_id, org_id=1, method='POST',
                                 json_body={'user_id': 2, 'role': 'admin'})
            self.assertEqual(code, 200)
            client.add_org_member.assert_called_once_with(1, role='admin', user_id=2)
            code, _ = self._call('add_org_member', self.admin_id, org_id=1, method='POST',
                                 json_body={'user_id': 2, 'role': 'reviewer'})
            self.assertEqual(code, 400)
            code, _ = self._call('set_org_member_role', self.admin_id, org_id=1, user_pk=2, method='PATCH',
                                 json_body={'role': 'admin'})
            self.assertEqual(code, 200)
            client.set_org_member_role.assert_called_once_with(1, 2, 'admin')

    def test_storage_proxies(self):
        client = self._client()
        client.list_storages.side_effect = [[{'id': 1, 'title': 'src'}], [{'id': 2, 'title': 'dst'}]]
        client.create_storage.return_value = {'id': 3}
        client.sync_storage.return_value = {'id': 3, 'status': 'completed'}
        client.delete_storage.return_value = {}
        with self._patch_client(client):
            code, body = self._call('list_storages', self.annotator_id, ls_project_id=self.ls_project_id)
            self.assertEqual(code, 200)
            self.assertEqual(body['result'], {'import': [{'id': 1, 'title': 'src'}],
                                              'export': [{'id': 2, 'title': 'dst'}]})
            code, _ = self._call('create_storage', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={'storage_type': 'localfiles', 'export': True,
                                                           'payload': {'project': self.ls_project_id,
                                                                       'title': 'dst',
                                                                       'path': '/mnt/admin/result'}})
            self.assertEqual(code, 200)
            client.create_storage.assert_called_once_with('localfiles', {
                'project': self.ls_project_id, 'title': 'dst', 'path': '/mnt/admin/result'}, export=True)
            code, _ = self._call('sync_storage', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', storage_type='localfiles', storage_id=3,
                                 json_body={'export': True})
            self.assertEqual(code, 200)
            client.sync_storage.assert_called_once_with('localfiles', 3, export=True)
            code, _ = self._call('delete_storage', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='DELETE', storage_type='localfiles', storage_id=3, query_string='export=true')
            self.assertEqual(code, 200)
            client.delete_storage.assert_called_once_with('localfiles', 3, export=True)
            code, _ = self._call('create_storage', self.annotator_id, ls_project_id=self.ls_project_id,
                                 method='POST', json_body={'storage_type': 's3/../x', 'payload': {}})
            self.assertEqual(code, 400)
            code, _ = self._call('list_storages', self.outsider_id, ls_project_id=self.ls_project_id)
            self.assertEqual(code, 403)

    def test_webhook_proxies(self):
        client = self._client(list_webhooks=[{'id': 1}], create_webhook={'id': 1}, delete_webhook={})
        with self._patch_client(client):
            code, body = self._call('list_webhooks', self.annotator_id, ls_project_id=self.ls_project_id)
            self.assertEqual(code, 200)
            self.assertEqual(body['result'], [{'id': 1}])
            code, _ = self._call('create_webhook', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'url': 'http://platform/labelstudio_modelview/api/webhook?token=t',
                                            'actions': ['ANNOTATION_CREATED'], 'send_payload': True})
            self.assertEqual(code, 200)
            client.create_webhook.assert_called_once_with(
                'http://platform/labelstudio_modelview/api/webhook?token=t', project_id=self.ls_project_id,
                actions=['ANNOTATION_CREATED'], send_payload=True)
            code, _ = self._call('delete_webhook', self.admin_id, method='DELETE', webhook_id=1)
            self.assertEqual(code, 200)
            client.delete_webhook.assert_called_once_with(1)
            code, _ = self._call('create_webhook', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'actions': ['ANNOTATION_CREATED']})
            self.assertEqual(code, 400)


class AssignmentTest(_Fixture):

    def test_assign_by_person_explicit_task(self):
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id})
        with self._patch_client(client):
            code, body = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                    json_body={'assignee_id': self.annotator_id, 'task_ids': [101],
                                               'due_date': '2027-01-10 12:00:00'})
        self.assertEqual(code, 200)
        client.get_task.assert_called_once_with(101)
        row = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=101).one()
        self.assertEqual(row.assignee_id, self.annotator_id)
        self.assertEqual(row.status, 'assigned')
        self.assertEqual(row.due_date, datetime.datetime(2027, 1, 10, 12, 0, 0))
        self.assertEqual(body['result']['count'], 1)

    def test_assign_task_from_other_project_400(self):
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id + 55})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.annotator_id, 'task_ids': [101]})
        self.assertEqual(code, 400)
        self.assertEqual(db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).count(), 0)

    def test_assign_by_count_skips_already_assigned(self):
        self._seed_assignment(1, assignee_id=self.reviewer_id)
        ls_tasks = {'count': 5, 'next': None, 'results': [{'id': i} for i in (1, 2, 3, 4, 5)]}
        client = self._client(list_tasks=ls_tasks)
        with self._patch_client(client):
            code, body = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                    json_body={'assignee_ids': [self.annotator_id, self.reviewer_id], 'count': 4})
        self.assertEqual(code, 200)
        rows = (db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id)
                .order_by(LabelAssignment.ls_task_id).all())
        self.assertEqual([(r.ls_task_id, r.assignee_id) for r in rows], [
            (1, self.reviewer_id), (2, self.annotator_id), (3, self.reviewer_id),
            (4, self.annotator_id), (5, self.reviewer_id)])
        self.assertEqual(body['result']['count'], 4)
        self.assertEqual(body['result']['task_ids'], [2, 3, 4, 5])

    def test_assign_by_count_no_available_task_400(self):
        self._seed_assignment(1)
        client = self._client(list_tasks={'count': 1, 'next': None, 'results': [{'id': 1}]})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.annotator_id, 'count': 2})
        self.assertEqual(code, 400)

    def test_assign_count_limits_to_available(self):
        ls_tasks = {'count': 2, 'next': None, 'results': [{'id': 1}, {'id': 2}]}
        client = self._client(list_tasks=ls_tasks)
        with self._patch_client(client):
            code, body = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                    json_body={'assignee_id': self.annotator_id, 'count': 5})
        self.assertEqual(code, 200)
        self.assertEqual(body['result']['count'], 2)
        self.assertEqual(body['result']['requested'], 5)

    def test_assign_to_non_member_400(self):
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.outsider_id, 'task_ids': [101]})
        self.assertEqual(code, 400)
        client.get_task.assert_not_called()

    def test_assign_duplicate_active_400(self):
        self._seed_assignment(101)
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.reviewer_id, 'task_ids': [101]})
        self.assertEqual(code, 400)
        row = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=101).one()
        self.assertEqual(row.assignee_id, self.annotator_id)

    def test_reassign_allowed_after_rejected_review(self):
        self._seed_assignment(101, status='reviewed')
        self._seed_review(101, decision='rejected', score=30)
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.reviewer_id, 'task_ids': [101]})
        self.assertEqual(code, 200)
        db.session.expire_all()
        row = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=101).one()
        self.assertEqual(row.assignee_id, self.reviewer_id)
        self.assertEqual(row.status, 'assigned')

    def test_reassign_rejected_after_approved_review(self):
        self._seed_assignment(101, status='reviewed')
        self._seed_review(101, decision='approved', score=90)
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.reviewer_id, 'task_ids': [101]})
        self.assertEqual(code, 400)

    def test_assign_requires_target_and_source(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.annotator_id})
            self.assertEqual(code, 400)
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_ids': [101]})
            self.assertEqual(code, 400)

    def test_assign_invalid_due_date_400(self):
        client = self._client(get_task={'id': 101, 'project': self.ls_project_id})
        with self._patch_client(client):
            code, _ = self._call('assign_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'assignee_id': self.annotator_id, 'task_ids': [101],
                                            'due_date': '2027/01/10'})
        self.assertEqual(code, 400)

    def test_release_deletes_assignment(self):
        self._seed_assignment(101, status='assigned')
        self._seed_assignment(102, assignee_id=self.reviewer_id, status='in_progress')
        code, body = self._call('release_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                json_body={'task_ids': [101, 102]})
        self.assertEqual(code, 200)
        self.assertEqual(body['result']['count'], 2)
        self.assertEqual(db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).count(), 0)

    def test_release_submitted_task_400_keeps_row(self):
        self._seed_assignment(101, status='submitted')
        code, _ = self._call('release_tasks', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                             json_body={'task_ids': [101]})
        self.assertEqual(code, 400)
        self.assertEqual(db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).count(), 1)

    def test_list_assignments_filters(self):
        self._seed_assignment(101, assignee_id=self.annotator_id, status='submitted')
        self._seed_assignment(102, assignee_id=self.reviewer_id, status='assigned')
        code, body = self._call('list_assignments', self.annotator_id, ls_project_id=self.ls_project_id,
                                query_string='assignee_id=%d&status=submitted' % self.annotator_id)
        self.assertEqual(code, 200)
        self.assertEqual(body['result']['count'], 1)
        self.assertEqual(body['result']['data'][0]['ls_task_id'], 101)


class ReviewQualityTest(_Fixture):

    def test_review_approved_records_review_and_quality(self):
        self._seed_assignment(500, status='submitted')
        client = self._client(list_annotations=[{'id': 900, 'was_cancelled': False}],
                              review_annotation={'id': 900, 'reviewed': True})
        with self._patch_client(client):
            code, body = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                    json_body={'task_id': 500, 'decision': 'approved', 'score': 80,
                                               'comment': '标注准确'})
        self.assertEqual(code, 200)
        client.list_annotations.assert_called_once_with(500)
        client.review_annotation.assert_called_once_with(900, True)
        review = db.session.query(LabelReview).filter_by(ls_project_id=self.ls_project_id, ls_task_id=500).one()
        self.assertEqual(review.ls_annotation_id, 900)
        self.assertEqual(review.assignee_id, self.annotator_id)
        self.assertEqual(review.reviewer_id, self.reviewer_id)
        self.assertEqual(review.decision, 'approved')
        self.assertEqual(review.score, 80.0)
        self.assertEqual(review.comment, '标注准确')
        db.session.expire_all()
        assignment = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=500).one()
        self.assertEqual(assignment.status, 'reviewed')
        quality = db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id,
                                                            user_id=self.annotator_id).one()
        self.assertEqual((quality.submitted_count, quality.approved_count, quality.rejected_count), (1, 1, 0))
        self.assertEqual(quality.avg_score, 80.0)
        self.assertEqual(quality.quality_score, 80.0)
        self.assertIsNotNone(quality.last_calculated_on)
        self.assertEqual(body['result']['review']['decision'], 'approved')
        self.assertEqual(body['result']['quality']['quality_score'], 80.0)

    def test_review_rejected_then_approved_quality_formula(self):
        self._seed_assignment(500, status='submitted')
        self._seed_assignment(501, status='submitted')
        client = mock.Mock()
        client.list_annotations.side_effect = [[{'id': 900}], [{'id': 901}]]
        client.review_annotation.return_value = {'id': 900, 'reviewed': True}
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved', 'score': 80})
            self.assertEqual(code, 200)
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 501, 'decision': 'rejected', 'score': 40})
            self.assertEqual(code, 200)
        db.session.expire_all()
        quality = db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id,
                                                            user_id=self.annotator_id).one()
        self.assertEqual((quality.submitted_count, quality.approved_count, quality.rejected_count), (2, 1, 1))
        self.assertEqual(quality.avg_score, 60.0)
        self.assertEqual(quality.quality_score, 30.0)

    def test_review_explicit_annotation_id_verifies_task(self):
        self._seed_assignment(500, status='submitted')
        client = self._client(get_annotation={'id': 901, 'task': 500},
                              review_annotation={'id': 901, 'reviewed': False})
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'rejected', 'annotation_id': 901})
        self.assertEqual(code, 200)
        client.review_annotation.assert_called_once_with(901, False)
        client.list_annotations.assert_not_called()

    def test_review_annotation_id_mismatch_400(self):
        self._seed_assignment(500, status='submitted')
        client = self._client(get_annotation={'id': 901, 'task': 999})
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved', 'annotation_id': 901})
        self.assertEqual(code, 400)
        client.review_annotation.assert_not_called()

    def test_review_multiple_annotations_requires_annotation_id(self):
        self._seed_assignment(500, status='submitted')
        client = self._client(list_annotations=[{'id': 900}, {'id': 901}])
        with self._patch_client(client):
            code, body = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                    json_body={'task_id': 500, 'decision': 'approved'})
        self.assertEqual(code, 400)
        self.assertIn('annotation_id', body['message'])
        client.review_annotation.assert_not_called()

    def test_review_without_annotation_400(self):
        self._seed_assignment(500, status='submitted')
        client = self._client(list_annotations=[])
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved'})
        self.assertEqual(code, 400)
        client.review_annotation.assert_not_called()

    def test_review_self_forbidden(self):
        self._seed_assignment(500, status='submitted')
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('review_task', self.annotator_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved'})
        self.assertEqual(code, 403)
        client.review_annotation.assert_not_called()
        self.assertEqual(db.session.query(LabelReview).filter_by(ls_project_id=self.ls_project_id).count(), 0)

    def test_review_task_not_submitted_400(self):
        self._seed_assignment(500, status='assigned')
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved'})
        self.assertEqual(code, 400)
        client.review_annotation.assert_not_called()

    def test_review_without_assignment_400(self):
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved'})
        self.assertEqual(code, 400)

    def test_review_ls_writeback_failure_502_no_platform_record(self):
        self._seed_assignment(500, status='submitted')
        client = self._client(list_annotations=[{'id': 900}])
        client.review_annotation.side_effect = ls_client.LabelStudioAPIError('LS 拒绝', status_code=400)
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved', 'score': 80})
        self.assertEqual(code, 502)
        self.assertEqual(db.session.query(LabelReview).filter_by(ls_project_id=self.ls_project_id).count(), 0)
        db.session.expire_all()
        assignment = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=500).one()
        self.assertEqual(assignment.status, 'submitted')
        self.assertEqual(db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id).count(), 0)

    def test_review_invalid_decision_or_score_400(self):
        self._seed_assignment(500, status='submitted')
        client = self._client()
        with self._patch_client(client):
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'maybe'})
            self.assertEqual(code, 400)
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved', 'score': 150})
            self.assertEqual(code, 400)
            code, _ = self._call('review_task', self.reviewer_id, ls_project_id=self.ls_project_id, method='POST',
                                 json_body={'task_id': 500, 'decision': 'approved', 'score': -1})
            self.assertEqual(code, 400)
        client.review_annotation.assert_not_called()

    def test_quality_query_and_permission(self):
        self._seed_assignment(500, status='submitted')
        self._seed_review(500, decision='approved', score=80)
        recalculate_quality(self.ls_project_id)
        db.session.commit()
        code, body = self._call('list_quality', self.reviewer_id, ls_project_id=self.ls_project_id,
                                query_string='user_id=%d' % self.annotator_id)
        self.assertEqual(code, 200)
        item = body['result']['data'][0]
        self.assertEqual(item['user_id'], self.annotator_id)
        self.assertEqual(item['quality_score'], 80.0)
        self.assertIn('lst-annotator-', item['username'])
        code, _ = self._call('list_quality', self.outsider_id, ls_project_id=self.ls_project_id)
        self.assertEqual(code, 403)


class WebhookTest(_Fixture):

    TOKEN = 'hook-token-abc'

    def _post(self, payload, token=TOKEN):
        url = '/labelstudio_modelview/api/webhook'
        if token is not None:
            url += '?token=%s' % token
        with mock.patch.dict(conf, {'LABEL_STUDIO_WEBHOOK_TOKEN': self.TOKEN}):
            with app.test_request_context(url, method='POST', json=payload):
                ret = view_labelstudio.label_studio_webhook()
        if isinstance(ret, tuple):
            resp, status = ret
        else:
            resp, status = ret, ret.status_code
        return SimpleNamespace(status_code=status, payload=resp.get_json())

    def test_missing_token_403(self):
        resp = self._post({'action': 'TASKS_CREATED'}, token=None)
        self.assertEqual(resp.status_code, 403)

    def test_wrong_token_403(self):
        resp = self._post({'action': 'TASKS_CREATED'}, token='wrong')
        self.assertEqual(resp.status_code, 403)

    def test_server_token_not_configured_403(self):
        with mock.patch.dict(conf, {'LABEL_STUDIO_WEBHOOK_TOKEN': ''}):
            with app.test_request_context('/labelstudio_modelview/api/webhook?token=%s' % self.TOKEN,
                                          method='POST', json={'action': 'TASKS_CREATED'}):
                ret = view_labelstudio.label_studio_webhook()
        status = ret[1] if isinstance(ret, tuple) else ret.status_code
        self.assertEqual(status, 403)

    def test_missing_action_400(self):
        resp = self._post({'project': {'id': self.ls_project_id}})
        self.assertEqual(resp.status_code, 400)

    def test_tasks_created_syncs_counts_from_project(self):
        resp = self._post({'action': 'TASKS_CREATED', 'project': {'id': self.ls_project_id, 'title': 'T',
                                                                   'task_number': 5, 'finished_task_number': 2},
                           'tasks': [{'id': 1}, {'id': 2}]})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.payload['result']['handled'])
        db.session.expire_all()
        binding = db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one()
        self.assertEqual((binding.task_number, binding.finished_task_number), (5, 2))
        self.assertIsNotNone(binding.last_synced_on)

    def test_tasks_created_increments_without_counts(self):
        resp = self._post({'action': 'TASKS_CREATED', 'project': {'id': self.ls_project_id},
                           'tasks': [{'id': 1}, {'id': 2}, {'id': 3}]})
        self.assertEqual(resp.status_code, 200)
        db.session.expire_all()
        binding = db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one()
        self.assertEqual(binding.task_number, 3)

    def test_annotation_created_marks_submitted_and_recalculates_quality(self):
        self._seed_assignment(500, status='assigned')
        resp = self._post({'action': 'ANNOTATION_CREATED', 'project': {'id': self.ls_project_id},
                           'annotation': {'id': 900, 'task': 500}})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.payload['result']['handled'])
        db.session.expire_all()
        assignment = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=500).one()
        self.assertEqual(assignment.status, 'submitted')
        quality = db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id,
                                                            user_id=self.annotator_id).one()
        self.assertEqual(quality.submitted_count, 1)

    def test_annotations_created_list(self):
        self._seed_assignment(500, status='assigned')
        self._seed_assignment(501, status='assigned')
        resp = self._post({'action': 'ANNOTATIONS_CREATED', 'project': {'id': self.ls_project_id},
                           'annotation': [{'id': 900, 'task': 500}, {'id': 901, 'task': 501}]})
        self.assertEqual(resp.status_code, 200)
        db.session.expire_all()
        statuses = {row.ls_task_id: row.status for row in
                    db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).all()}
        self.assertEqual(statuses, {500: 'submitted', 501: 'submitted'})

    def test_annotation_updated_resubmits_rejected_task(self):
        self._seed_assignment(500, status='reviewed')
        resp = self._post({'action': 'ANNOTATION_UPDATED', 'project': {'id': self.ls_project_id},
                           'annotation': {'id': 900, 'task': 500}})
        self.assertEqual(resp.status_code, 200)
        db.session.expire_all()
        assignment = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id, ls_task_id=500).one()
        self.assertEqual(assignment.status, 'submitted')

    def test_project_updated_syncs_title_and_completed_state(self):
        resp = self._post({'action': 'PROJECT_UPDATED', 'project': {'id': self.ls_project_id, 'title': '最新标题',
                                                                      'state': 'COMPLETED'}})
        self.assertEqual(resp.status_code, 200)
        db.session.expire_all()
        binding = db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one()
        self.assertEqual(binding.title, '最新标题')
        self.assertEqual(binding.status, 'completed')

    def test_project_updated_without_state_keeps_status(self):
        resp = self._post({'action': 'PROJECT_UPDATED', 'project': {'id': self.ls_project_id, 'title': '标题2'}})
        self.assertEqual(resp.status_code, 200)
        db.session.expire_all()
        binding = db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).one()
        self.assertEqual(binding.title, '标题2')
        self.assertEqual(binding.status, 'annotating')

    def test_project_deleted_cleans_platform_rows(self):
        self._seed_assignment(500, status='submitted')
        self._seed_review(500)
        recalculate_quality(self.ls_project_id)
        db.session.commit()
        resp = self._post({'action': 'PROJECT_DELETED', 'project': {'id': self.ls_project_id}})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(db.session.query(LabelProject).filter_by(ls_project_id=self.ls_project_id).first())
        self.assertEqual(db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).count(), 0)
        self.assertEqual(db.session.query(LabelReview).filter_by(ls_project_id=self.ls_project_id).count(), 0)
        self.assertEqual(db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id).count(), 0)

    def test_tasks_deleted_removes_assignments_and_recalculates_quality(self):
        self._seed_assignment(500, status='submitted')
        self._seed_assignment(501, status='submitted')
        resp = self._post({'action': 'TASKS_DELETED', 'project': {'id': self.ls_project_id},
                           'tasks': [{'id': 500}]})
        self.assertEqual(resp.status_code, 200)
        db.session.expire_all()
        rows = db.session.query(LabelAssignment).filter_by(ls_project_id=self.ls_project_id).all()
        self.assertEqual([row.ls_task_id for row in rows], [501])
        quality = db.session.query(LabelQuality).filter_by(ls_project_id=self.ls_project_id,
                                                            user_id=self.annotator_id).one()
        self.assertEqual(quality.submitted_count, 1)

    def test_unhandled_action_is_noop(self):
        resp = self._post({'action': 'PROJECT_CREATED', 'project': {'id': self.ls_project_id, 'title': 'x'}})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.payload['result']['handled'])

    def test_unbound_project_is_noop(self):
        resp = self._post({'action': 'ANNOTATION_CREATED', 'project': {'id': self.ls_project_id + 777},
                           'annotation': {'id': 1, 'task': 2}})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.payload['result']['handled'])

    def test_webhook_route_registered(self):
        rules = {str(rule) for rule in app.url_map.iter_rules()}
        self.assertIn('/labelstudio_modelview/api/webhook', rules)


if __name__ == '__main__':
    unittest.main()
