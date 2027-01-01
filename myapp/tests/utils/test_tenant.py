"""多租户隔离（L29-4）：租户=MyUser.org，开关 ENABLE_MULTI_TENANT，三级可见范围，org 只读。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_job import Job_Template
from myapp.models.model_team import Project
from myapp.security import MyUser, MyUserRemoteUserModelView_Base
from myapp.utils import tenant
from myapp.views.baseSQLA import MyappSQLAInterface

USERS = [('tenant-a1', 'org-a'), ('tenant-a2', 'org-a'), ('tenant-b1', 'org-b')]
PROJECTS = ['tenant-proj-a1', 'tenant-proj-a2', 'tenant-proj-b1', 'tenant-proj-null']


def _cleanup():
    db.session.query(Project).filter(Project.name.in_(PROJECTS)).delete(synchronize_session=False)
    for username, _ in USERS:
        u = db.session.query(MyUser).filter_by(username=username).first()
        if u:
            db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': u.id})
            db.session.query(MyUser).filter(MyUser.id == u.id).delete()
    db.session.commit()


def _mk_user(username, org):
    u = MyUser(username=username, email='%s@example.com' % username, active=True,
               first_name=username, last_name=username, org=org)
    db.session.add(u)
    db.session.commit()
    return u


def _mk_project(name, creator_id):
    p = Project(name=name, describe='d', type='org', expand='{}', created_by_fk=creator_id)
    db.session.add(p)
    db.session.commit()
    return p


class TestTenantScope(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _cleanup()
        cls.u_a1 = _mk_user(*USERS[0])
        cls.u_a2 = _mk_user(*USERS[1])
        cls.u_b1 = _mk_user(*USERS[2])
        cls.p_a1 = _mk_project(PROJECTS[0], cls.u_a1.id)
        cls.p_a2 = _mk_project(PROJECTS[1], cls.u_a2.id)
        cls.p_b1 = _mk_project(PROJECTS[2], cls.u_b1.id)
        cls.p_null = _mk_project(PROJECTS[3], None)

    @classmethod
    def tearDownClass(cls):
        _cleanup()

    def _names(self, query):
        return {p.name for p in query.all() if p.name in PROJECTS}

    def test_switch_off_returns_all(self):
        with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': False}):
            names = self._names(tenant.apply_tenant_filter(db.session.query(Project), Project))
        self.assertEqual(names, set(PROJECTS))

    def test_system_user_sees_all(self):
        admin = MyUser(username='admin', org='')
        with app.test_request_context():
            g.user = admin
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                names = self._names(tenant.apply_tenant_filter(db.session.query(Project), Project))
        self.assertEqual(names, set(PROJECTS))

    def test_tenant_user_sees_same_org_and_ownerless_rows(self):
        with app.test_request_context():
            g.user = self.u_a1
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                names = self._names(tenant.apply_tenant_filter(db.session.query(Project), Project))
        self.assertEqual(names, {'tenant-proj-a1', 'tenant-proj-a2', 'tenant-proj-null'})

    def test_unscoped_table_not_filtered(self):
        with app.test_request_context():
            g.user = self.u_a1
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                q = tenant.apply_tenant_filter(db.session.query(Job_Template), Job_Template)
        self.assertNotIn('ab_user', str(q).lower())

    def test_interface_applies_tenant_filter(self):
        interface = MyappSQLAInterface(Project)
        with app.test_request_context():
            g.user = self.u_a1
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                query = interface._get_base_query(query=db.session.query(Project))
                names = self._names(query)
        self.assertNotIn('tenant-proj-b1', names)
        self.assertIn('tenant-proj-a1', names)

    def test_filter_rows_by_username(self):
        rows = [{'username': 'tenant-a1'}, {'username': 'tenant-a2'}, {'username': 'tenant-b1'}, {'username': ''}]
        with app.test_request_context():
            g.user = self.u_a1
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                kept = tenant.filter_rows(rows, g.user)
        self.assertEqual([r['username'] for r in kept], ['tenant-a1', 'tenant-a2', ''])
        with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': False}):
            self.assertEqual(len(tenant.filter_rows(rows, self.u_a1)), 4)

    def test_node_in_tenant(self):
        with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
            self.assertTrue(tenant.node_in_tenant({'org': 'org-a'}, self.u_a1))
            self.assertFalse(tenant.node_in_tenant({'org': 'org-b'}, self.u_a1))
            self.assertTrue(tenant.node_in_tenant({}, MyUser(username='admin', org='')))
        with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': False}):
            self.assertTrue(tenant.node_in_tenant({'org': 'org-b'}, self.u_a1))


class TestSystemUser(unittest.TestCase):

    def test_system_user_rules(self):
        self.assertTrue(MyUser(username='admin', org='').is_system())
        self.assertTrue(MyUser(username='x', org='system').is_system())
        self.assertTrue(MyUser(username='x', org='').is_system())
        self.assertTrue(MyUser(username='x', org=None).is_system())
        self.assertFalse(MyUser(username='x', org='org-a').is_system())

    def test_multi_tenant_enabled_reads_conf(self):
        with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
            self.assertTrue(tenant.multi_tenant_enabled())
        with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': False}):
            self.assertFalse(tenant.multi_tenant_enabled())


class TestOrgReadonly(unittest.TestCase):

    def test_org_field_readonly_for_tenant_user(self):
        view = MyUserRemoteUserModelView_Base()
        self.addCleanup(lambda: view.add_form_extra_fields.pop('org', None) if isinstance(view.add_form_extra_fields, dict) else None)
        with app.test_request_context():
            g.user = MyUser(username='tenant-a1', org='org-a')
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                view.pre_add_web()
            field = view.add_form_extra_fields['org']
            self.assertTrue(field.kwargs.get('render_kw').get('readonly'))
            self.assertEqual(field.kwargs.get('default'), 'org-a')

    def test_org_change_rejected_for_tenant_user(self):
        with app.test_request_context():
            g.user = MyUser(username='tenant-a1', org='org-a')
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                with self.assertRaises(MyappException):
                    MyUserRemoteUserModelView_Base._check_tenant_org({'org': 'org-b'})
                MyUserRemoteUserModelView_Base._check_tenant_org({'org': 'org-a'})

    def test_system_user_can_change_org(self):
        with app.test_request_context():
            g.user = MyUser(username='admin', org='')
            with mock.patch.dict(conf, {'ENABLE_MULTI_TENANT': True}):
                MyUserRemoteUserModelView_Base._check_tenant_org({'org': 'org-b'})


if __name__ == '__main__':
    unittest.main()
