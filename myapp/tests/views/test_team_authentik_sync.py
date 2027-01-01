# Authentik 组同步 hooks（环境受限档）：项目组/成员 CRUD 触发 Authentik 组对齐，
# 同步失败显式上抛（铁律 8），未配置时 WARN 跳过不阻塞业务。
import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from myapp import app, db
from myapp.views import view_team
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser


def _make_user(username, email):
    user = MyUser(username=username, email=email, active=True,
                  first_name=username, last_name=username)
    db.session.add(user)
    db.session.commit()
    return user


def _cleanup_user(username):
    user = db.session.query(MyUser).filter_by(username=username).first()
    if user is not None:
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
        db.session.query(MyUser).filter(MyUser.id == user.id).delete()
        db.session.commit()


def _make_project(name, project_type='org'):
    db.session.query(Project).filter(Project.name == name, Project.type == project_type).delete()
    db.session.commit()
    project = Project(name=name, type=project_type, describe='', expand='{}')
    db.session.add(project)
    db.session.commit()
    return project


def _cleanup_project(project_id):
    db.session.query(Project_User).filter(Project_User.project_id == project_id).delete()
    db.session.query(Project).filter(Project.id == project_id).delete()
    db.session.commit()


class TeamAuthentikSyncTest(unittest.TestCase):
    """view_team hooks 的 Authentik 同步行为契约。"""

    def tearDown(self):
        db.session.rollback()

    def _sync(self, project):
        view_team._sync_authentik_group(project)

    def test_project_add_triggers_sync(self):
        project = _make_project('sync-add-项目')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                gc.return_value = fake
                view_team._on_project_added(project)
            fake.sync_group.assert_called_once()
            args = fake.sync_group.call_args.args
            self.assertEqual(args[0], project.id)
            self.assertEqual(args[1], 'sync-add-项目')
        finally:
            _cleanup_project(project.id)

    def test_project_rename_triggers_sync(self):
        project = _make_project('sync-rename-项目')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                gc.return_value = fake
                # 模拟 pre_update：改名前先建同名新对象触发比对
                view_team._on_project_updated(project, '旧名-sync-rename')
            fake.sync_group.assert_called_once()
            self.assertEqual(fake.sync_group.call_args.args[1], 'sync-rename-项目')
        finally:
            _cleanup_project(project.id)

    def test_project_rename_no_change_skips_sync(self):
        project = _make_project('sync-same-项目')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                gc.return_value = fake
                view_team._on_project_updated(project, 'sync-same-项目')
            fake.sync_group.assert_not_called()
        finally:
            _cleanup_project(project.id)

    def test_project_delete_triggers_delete_group(self):
        project = _make_project('sync-del-项目')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                gc.return_value = fake
                view_team._on_project_deleted(project)
            fake.delete_group.assert_called_once_with('sync-del-项目')
        finally:
            _cleanup_project(project.id)

    def test_member_add_remove_triggers_sync(self):
        project = _make_project('sync-members-项目')
        user = _make_user('sync-member-user', 'sync-member@example.com')
        try:
            member = Project_User(role='dev', user=user, project=project)
            db.session.add(member)
            db.session.commit()
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                gc.return_value = fake
                view_team._on_member_changed(project)
            fake.sync_group.assert_called_once()
            self.assertEqual(fake.sync_group.call_args.args[0], project.id)
            self.assertIn('sync-member@example.com', fake.sync_group.call_args.args[2])
        finally:
            _cleanup_project(project.id)
            _cleanup_user('sync-member-user')

    def test_sync_failure_propagates(self):
        project = _make_project('sync-fail-项目')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                fake.sync_group.side_effect = RuntimeError('Authentik 不可达')
                gc.return_value = fake
                with self.assertRaises(RuntimeError):
                    view_team._on_project_added(project)
        finally:
            _cleanup_project(project.id)

    def test_unconfigured_client_skips_without_error(self):
        project = _make_project('sync-skip-项目')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client', return_value=None):
                view_team._on_project_added(project)  # 不抛
        finally:
            _cleanup_project(project.id)

    def test_updated_non_org_project_skips_sync(self):
        # job-template/模板分组改名不得触发组同步（防误建 cube-<模板名> 组/误清空同名 org 组成员）
        project = _make_project('sync-tpl-分组', project_type='job-template')
        try:
            with mock.patch('myapp.utils.authentik_sync.get_client') as gc:
                fake = mock.Mock()
                gc.return_value = fake
                view_team._on_project_updated(project, '旧名-sync-tpl')
            fake.sync_group.assert_not_called()
        finally:
            _cleanup_project(project.id)

    def test_post_add_sync_failure_rolls_back_project_row(self):
        # 同步失败时回滚刚建的项目组行（防假成功残留，重试不再撞唯一约束）
        from myapp.views.view_team import Project_ModelView_org_Api
        from flask import g
        admin = db.session.query(MyUser).filter_by(username='admin').first()
        project = Project(name='sync-rollback-项目', type='org', describe='', expand='{}')
        with app.test_request_context():
            g.user = admin
            with mock.patch.object(view_team, '_on_project_added',
                                   side_effect=RuntimeError('Authentik 不可达')):
                with self.assertRaises(RuntimeError):
                    Project_ModelView_org_Api().post_add(project)
        db.session.expire_all()
        leftover = db.session.query(Project).filter(Project.name == 'sync-rollback-项目').first()
        self.assertIsNone(leftover, '同步失败后项目组行应被回滚删除')


if __name__ == '__main__':
    unittest.main()
