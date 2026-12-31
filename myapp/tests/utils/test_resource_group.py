"""R3 成员可用资源组（Project_User.org）消费点：解析 / 可用集 / 校验 / 调度合并 / 视图接线。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_resource_group.py'
"""
import ast
import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from sqlalchemy import text

from myapp import db
from myapp.exceptions import MyappException
from myapp.utils import core
from myapp.utils.resource_group import (
    allowed_orgs,
    apply_org_constraint,
    project_orgs,
    resolve_task_org,
    split_orgs,
)

REPO = Path(__file__).resolve().parents[3]


def _user(admin=False, uid=1, name='u'):
    return SimpleNamespace(id=uid, username=name, is_admin=lambda: admin)


def _project(expand='{"org": "a,b"}', pid=1):
    return SimpleNamespace(id=pid, name='proj', expand=expand)


def _db_with_member(org):
    fake_db = mock.Mock()
    fake_db.session.query.return_value.filter_by.return_value.first.return_value = (
        SimpleNamespace(org=org) if org is not None else None)
    return fake_db


def _effective_org(node_selector):
    node_selector_map, node_affinity = core.get_node_selector(node_selector)
    if node_affinity:
        return node_affinity['requiredDuringSchedulingIgnoredDuringExecution']['nodeSelectorTerms'][0][
            'matchExpressions'][0]['values']
    return [node_selector_map['org']]


class TestSplitOrgs(unittest.TestCase):

    def test_string_list_and_dedupe(self):
        self.assertEqual(split_orgs('a, b,,a'), ['a', 'b'])
        self.assertEqual(split_orgs(['b', 'a', 'b']), ['b', 'a'])
        self.assertEqual(split_orgs('a，b'), ['a', 'b'])

    def test_empty(self):
        for value in (None, '', '  ', [], {}):
            self.assertEqual(split_orgs(value), [])


class TestProjectOrgs(unittest.TestCase):

    def test_from_expand_string_list_and_default(self):
        self.assertEqual(project_orgs(_project('{"org": "a,b"}')), ['a', 'b'])
        self.assertEqual(project_orgs(_project('{"org": ["b", "a"]}')), ['b', 'a'])
        self.assertEqual(project_orgs(_project('{}')), ['public'])
        self.assertEqual(project_orgs(_project('')), ['public'])
        self.assertEqual(project_orgs(_project('not json')), ['public'])


class TestAllowedOrgs(unittest.TestCase):

    def test_admin_gets_all_project_orgs(self):
        with mock.patch('myapp.utils.resource_group.db') as fake_db:
            self.assertEqual(allowed_orgs(_project(), _user(admin=True)), ['a', 'b'])
        fake_db.session.query.assert_not_called()

    def test_member_without_row_gets_project_orgs(self):
        with mock.patch('myapp.utils.resource_group.db', _db_with_member(None)):
            self.assertEqual(allowed_orgs(_project(), _user()), ['a', 'b'])

    def test_member_with_empty_org_gets_project_orgs(self):
        with mock.patch('myapp.utils.resource_group.db', _db_with_member('')):
            self.assertEqual(allowed_orgs(_project(), _user()), ['a', 'b'])

    def test_member_restricted_to_subset(self):
        with mock.patch('myapp.utils.resource_group.db', _db_with_member('a')):
            self.assertEqual(allowed_orgs(_project(), _user()), ['a'])

    def test_member_org_outside_project_has_no_intersection(self):
        with mock.patch('myapp.utils.resource_group.db', _db_with_member('x')):
            self.assertEqual(allowed_orgs(_project(), _user()), [])


class TestResolveTaskOrg(unittest.TestCase):

    def test_empty_request_defaults_to_allowed(self):
        with mock.patch('myapp.utils.resource_group.allowed_orgs', return_value=['a', 'b']):
            self.assertEqual(resolve_task_org(_project(), _user(), ''), ['a', 'b'])

    def test_request_within_allowed_passes(self):
        with mock.patch('myapp.utils.resource_group.allowed_orgs', return_value=['a', 'b']):
            self.assertEqual(resolve_task_org(_project(), _user(), 'a'), ['a'])

    def test_request_outside_allowed_rejected(self):
        with mock.patch('myapp.utils.resource_group.allowed_orgs', return_value=['a']):
            with self.assertRaises(MyappException) as ctx:
                resolve_task_org(_project(), _user(), 'b')
        self.assertIn('b', str(ctx.exception))
        self.assertIn('a', str(ctx.exception))

    def test_no_allowed_org_rejected(self):
        with mock.patch('myapp.utils.resource_group.allowed_orgs', return_value=[]):
            with self.assertRaises(MyappException):
                resolve_task_org(_project(), _user(), '')


class TestApplyOrgConstraint(unittest.TestCase):

    def test_intersects_with_existing_org(self):
        self.assertEqual(_effective_org(apply_org_constraint('cpu=true;org=a,b', 'a')), ['a'])
        self.assertIn('cpu=true', apply_org_constraint('cpu=true;org=a,b', 'a'))

    def test_no_org_keeps_selector(self):
        self.assertEqual(apply_org_constraint('cpu=true;org=a,b', ''), 'cpu=true;org=a,b')

    def test_conflict_raises(self):
        with self.assertRaises(MyappException):
            apply_org_constraint('cpu=true;org=a,b', 'c')


class TestModelNodeSelector(unittest.TestCase):

    def test_task_org_narrows_project_orgs(self):
        from myapp.models.model_job import Task
        task = Task(name='t', resource_gpu='0', org='a')
        task.pipeline = SimpleNamespace(project=SimpleNamespace(node_selector='org=a,b'))
        self.assertEqual(_effective_org(task.get_node_selector()), ['a'])

    def test_task_without_org_keeps_project_orgs(self):
        from myapp.models.model_job import Task
        task = Task(name='t', resource_gpu='0', org='')
        task.pipeline = SimpleNamespace(project=SimpleNamespace(node_selector='org=a,b'))
        self.assertEqual(_effective_org(task.get_node_selector()), ['a', 'b'])

    def test_notebook_org_narrows_project_orgs(self):
        from myapp.models.model_notebook import Notebook
        notebook = Notebook(name='nb', resource_gpu='0', node_selector='', org='a')
        notebook.project = SimpleNamespace(node_selector='org=a,b')
        self.assertEqual(_effective_org(notebook.get_node_selector()), ['a'])

    def test_notebook_without_org_keeps_project_orgs(self):
        from myapp.models.model_notebook import Notebook
        notebook = Notebook(name='nb', resource_gpu='0', node_selector='', org='')
        notebook.project = SimpleNamespace(node_selector='org=a,b')
        self.assertEqual(_effective_org(notebook.get_node_selector()), ['a', 'b'])


class TestAllowedOrgsWithDbRows(unittest.TestCase):
    """真实库行：Project_User.org 与项目组 expand.org 的交集（查询链路验证）。"""

    NAME = 'r3-org-check-%d' % time.time()

    def test_member_row_restricts(self):
        from myapp.models.model_team import Project, Project_User
        user_id = db.session.execute(text('select id from ab_user order by id limit 1')).scalar()
        project = Project(name=self.NAME, describe='r3 org check', type='org', expand='{"org": "a,b"}')
        db.session.add(project)
        db.session.commit()
        db.session.add(Project_User(project_id=project.id, user_id=user_id, role='dev', org='a'))
        db.session.commit()
        try:
            self.assertEqual(allowed_orgs(project, _user(admin=False, uid=user_id)), ['a'])
            self.assertEqual(allowed_orgs(project, _user(admin=True, uid=user_id)), ['a', 'b'])
            with self.assertRaises(MyappException):
                resolve_task_org(project, _user(admin=False, uid=user_id), 'b')
        finally:
            db.session.rollback()
            db.session.query(Project_User).filter_by(project_id=project.id).delete()
            db.session.query(Project).filter_by(id=project.id).delete()
            db.session.commit()


class TestViewWiring(unittest.TestCase):
    """接线契约（静态）：任务/Notebook 的 pre_add/pre_update 必须经 resolve_task_org 校验资源组。"""

    def _assert_methods_call_resolve(self, rel_path, class_name):
        tree = ast.parse((REPO / rel_path).read_text(encoding='utf-8'))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
        for method_name in ('pre_add', 'pre_update'):
            method = next(node for node in cls.body
                          if isinstance(node, ast.FunctionDef) and node.name == method_name)
            calls = [node for node in ast.walk(method)
                     if isinstance(node, ast.Call)
                     and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'resolve_task_org']
            # pre_update 可直接调用 resolve_task_org，也可委托 pre_add（Notebook 既有写法）
            delegates = [node for node in ast.walk(method)
                         if isinstance(node, ast.Call)
                         and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'pre_add']
            self.assertTrue(calls or (method_name == 'pre_update' and delegates),
                            '%s.%s.%s 未校验资源组（既未调用 resolve_task_org 也未委托 pre_add）' % (
                                rel_path, class_name, method_name))

    def test_task_and_notebook_validate_org(self):
        self._assert_methods_call_resolve('myapp/views/view_task.py', 'Task_ModelView_Base')
        self._assert_methods_call_resolve('myapp/views/view_notebook.py', 'Notebook_ModelView_Base')


if __name__ == '__main__':
    unittest.main()
