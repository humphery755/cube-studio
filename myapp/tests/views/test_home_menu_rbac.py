"""R5 RBAC 菜单可见性（L29-2 / G1-5）：ENABLE_RBAC 开时非 admin 菜单按 role→permission 矩阵过滤。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_home_menu_rbac.py'
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from flask import g

from myapp import app, appbuilder, conf, db, security_manager
from myapp.views.home import Myapp
from myapp.views.menu_access import filter_menu_by_rbac, view_name_for_url


def _menu_view():
    return next(v for v in appbuilder.baseviews if isinstance(v, Myapp))


def _find(entries, name):
    for entry in entries:
        if entry.get('name') == name:
            return entry
        found = _find(entry.get('children', []), name)
        if found is not None:
            return found
    return None


def _urls(entries):
    urls = set()
    for entry in entries:
        if entry.get('children'):
            urls |= _urls(entry['children'])
        else:
            urls.add(entry.get('url'))
    return urls


class TestViewNameForUrl(unittest.TestCase):

    def test_known_api_urls_map_to_class_permission_name(self):
        self.assertEqual(view_name_for_url('/task_modelview/api/'), 'Task_ModelView_Api')
        self.assertEqual(view_name_for_url('/users/api/'), 'User_ModelView_Api')
        self.assertEqual(view_name_for_url('/log_modelview/api/'), 'LOG_ModelView_Api')
        self.assertEqual(view_name_for_url('/project_modelview/org/api/'), 'Project_ModelView_org_Api')

    def test_unknown_or_frontend_urls_return_none(self):
        self.assertIsNone(view_name_for_url('/frontend/nodeManage'))
        self.assertIsNone(view_name_for_url('/llm/api/'))
        self.assertIsNone(view_name_for_url(''))


class TestFilterMenuByRbac(unittest.TestCase):

    MENU = [
        {"name": 'group', "children": [
            {"name": 'biz', "menu_type": "api", "url": "/task_modelview/api/"},
            {"name": 'admin_only', "menu_type": "api", "url": "/users/api/"},
        ]},
        {"name": 'security', "children": [
            {"name": 'logs', "menu_type": "api", "url": "/log_modelview/api/"},
        ]},
        {"name": 'page', "menu_type": "innerRoute", "url": "/frontend/nodeManage"},
        {"name": 'unknown', "menu_type": "api", "url": "/llm/api/"},
    ]

    def test_removes_unauthorized_leaves_and_empty_groups(self):
        result = filter_menu_by_rbac(self.MENU, lambda perm, view: view != 'LOG_ModelView_Api')
        self.assertEqual([item['name'] for item in result], ['group', 'page', 'unknown'])
        self.assertEqual([child['name'] for child in result[0]['children']], ['biz', 'admin_only'])

    def test_checks_can_list_permission(self):
        seen = []

        def allowed(perm, view):
            seen.append((perm, view))
            return True

        filter_menu_by_rbac(self.MENU, allowed)
        self.assertEqual(sorted(seen), [
            ('can_list', 'LOG_ModelView_Api'),
            ('can_list', 'Task_ModelView_Api'),
            ('can_list', 'User_ModelView_Api'),
        ])

    def test_does_not_mutate_input(self):
        filter_menu_by_rbac(self.MENU, lambda perm, view: False)
        self.assertEqual(len(self.MENU), 4)
        self.assertEqual(len(self.MENU[0]['children']), 2)


class TestMenuEndpointRbac(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with app.app_context():
            security_manager.seed_rbac_matrices()
            db.session.commit()

    def setUp(self):
        self._uname = 'menu_rbac_%d' % time.time()

    def tearDown(self):
        from myapp.security import MyUser
        with app.app_context():
            row = db.session.query(MyUser).filter_by(username=self._uname).first()
            if row:
                db.session.delete(row)
            db.session.commit()

    def _gamma_username(self):
        with app.app_context():
            role = security_manager.find_role('Gamma')
            security_manager.add_org_user(
                self._uname, self._uname, '', '', '%s@test.com' % self._uname, [role],
                password='', hashed_password='Abcd1234')
        return self._uname

    def _menu_for(self, username, enabled):
        from myapp.security import MyUser
        with mock.patch.dict(conf, {'ENABLE_RBAC': enabled}):
            with app.test_request_context('/myapp/menu'):
                g.user = db.session.query(MyUser).filter_by(username=username).first()
                ret = _menu_view().menu()
                return ret.get_json() if hasattr(ret, 'get_json') else ret

    def test_gamma_hides_unauthorized_menus_and_keeps_business(self):
        # 初始授权矩阵：admin 域视图（Total_Resource/ChatLog）Gamma 无 can_list，菜单随之隐藏
        menu = self._menu_for(self._gamma_username(), True)
        self.assertIsNone(_find(menu, 'total_resource'))
        self.assertIsNone(_find(menu, 'chat_log'))
        self.assertIsNotNone(_find(menu, 'pipeline'))

    def test_admin_keeps_all_menus_with_rbac_on(self):
        menu = self._menu_for('admin', True)
        self.assertIsNotNone(_find(menu, 'total_resource'))
        self.assertIsNotNone(_find(menu, 'chat_log'))
        self.assertIsNotNone(_find(menu, 'security-user'))

    def test_switch_off_keeps_full_menu_for_non_admin(self):
        menu = self._menu_for(self._gamma_username(), False)
        self.assertIsNotNone(_find(menu, 'total_resource'))
        self.assertIsNotNone(_find(menu, 'chat_log'))
        self.assertIsNone(_find(menu, 'security-user'))  # 既有 is_admin 门禁，不受 RBAC 开关影响


if __name__ == '__main__':
    unittest.main()
