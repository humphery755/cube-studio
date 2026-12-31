"""R7 组织架构（L29-1 残留）：部门层级（parent_id 自引用）+ 成员归属（MyUser.department_id）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_department.py'
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import db
from myapp.exceptions import MyappException
from myapp.models.model_department import Department
from myapp.security import MyUser, MyUserRemoteUserModelView_Base
from myapp.views.view_department import (
    department_choices,
    validate_department,
    validate_department_delete,
)
from myapp.views.view_user_role import User_ModelView_Base


class TestDepartmentTree(unittest.TestCase):

    NAME = 'r7-dept-%d' % time.time()

    def setUp(self):
        self.created = []
        self.root = self._dept(self.NAME + '-root')
        self.child = self._dept(self.NAME + '-child', parent_id=self.root.id)
        self.grand = self._dept(self.NAME + '-grand', parent_id=self.child.id)

    def _dept(self, name, parent_id=None):
        dept = Department(name=name, parent_id=parent_id)
        db.session.add(dept)
        db.session.commit()
        self.created.append(dept.id)
        return dept

    def tearDown(self):
        db.session.rollback()
        for dept_id in reversed(self.created):
            row = db.session.query(Department).get(dept_id)
            if row:
                db.session.delete(row)
        db.session.commit()

    def test_path_joins_ancestors(self):
        self.assertEqual(self.grand.path, '%s-root/%s-child/%s-grand' % (self.NAME, self.NAME, self.NAME))
        self.assertEqual(self.root.path, self.NAME + '-root')

    def test_department_choices_contain_paths(self):
        choices = dict((k, v) for k, v in department_choices())
        self.assertEqual(choices.get(self.grand.id), self.grand.path)
        self.assertEqual(choices.get(self.root.id), self.root.path)

    def test_member_count(self):
        self.assertEqual(self.grand.member_count, 0)

    def test_validate_rejects_empty_and_duplicate_name(self):
        with self.assertRaises(MyappException):
            validate_department(Department(name='  ', parent_id=None))
        with self.assertRaises(MyappException):
            validate_department(Department(name=self.root.name, parent_id=None))

    def test_validate_rejects_self_and_descendant_parent(self):
        with self.assertRaises(MyappException):
            validate_department(Department(name=self.NAME + '-x', parent_id=self.child.id), exclude_id=self.child.id)
        with self.assertRaises(MyappException):
            validate_department(Department(name=self.NAME + '-y', parent_id=self.grand.id), exclude_id=self.child.id)

    def test_validate_accepts_valid_update(self):
        item = Department(name=self.NAME + '-child', parent_id=self.root.id)
        item.id = self.child.id
        validate_department(item, exclude_id=self.child.id)

    def test_delete_rejects_department_with_children(self):
        with self.assertRaises(MyappException):
            validate_department_delete(self.root)
        with self.assertRaises(MyappException):
            validate_department_delete(self.child)

    def test_delete_rejects_department_with_members(self):
        with db.session.begin_nested():
            user = db.session.query(MyUser).filter_by(username='admin').first()
            old = user.department_id
            user.department_id = self.grand.id
        db.session.commit()
        try:
            with self.assertRaises(MyappException):
                validate_department_delete(self.grand)
        finally:
            user = db.session.query(MyUser).filter_by(username='admin').first()
            user.department_id = old
            db.session.commit()

    def test_delete_allows_leaf_without_members(self):
        validate_department_delete(self.grand)


class TestUserDepartmentWiring(unittest.TestCase):

    def test_user_view_exposes_department(self):
        base = MyUserRemoteUserModelView_Base
        for columns in (base.add_columns, base.edit_columns, base.show_columns):
            self.assertIn('department_id', columns)
        self.assertIn('department_id', base.label_columns)
        self.assertIn('department_id', User_ModelView_Base.list_columns)


if __name__ == '__main__':
    unittest.main()
