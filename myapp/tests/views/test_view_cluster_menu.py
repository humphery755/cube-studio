import os
import sys
import unittest
from unittest import mock

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_home_menu.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from myapp import app, appbuilder
from myapp.views.home import Myapp


def _menu(is_admin):
    # FAB 4.3.7：视图实例挂在 appbuilder.baseviews（列表）
    view = next(v for v in appbuilder.baseviews if isinstance(v, Myapp))
    with app.test_request_context('/myapp/menu'):
        g.user = mock.Mock()
        g.user.is_admin = lambda: is_admin
        ret = view.menu()
        return ret.get_json() if hasattr(ret, 'get_json') else ret


def _find(entries, name):
    """菜单为三层结构（组→子分组→叶子），递归按 name 找条目。"""
    for entry in entries:
        if entry.get('name') == name:
            return entry
        found = _find(entry.get('children', []), name)
        if found is not None:
            return found
    return None


class TestClusterMenu(unittest.TestCase):
    def test_admin_gets_cluster_manage_entry(self):
        item = _find(_menu(True), 'cluster_manage')
        self.assertIsNotNone(item)
        self.assertEqual(item['menu_type'], 'innerRoute')
        self.assertNotIn('disable', item)
        self.assertTrue(item['url'].endswith('/frontend/clusterManage'))

    def test_non_admin_gets_no_cluster_manage_entry(self):
        self.assertIsNone(_find(_menu(False), 'cluster_manage'))

    def test_cluster_api_routes_registered(self):
        # 路由只经 myapp/views/__init__.py 的模块导入注册，本文件不直接 import view_cluster
        rules = [r.rule for r in app.url_map.iter_rules() if 'cluster' in r.rule]
        for rule in ('/cluster/api/list', '/cluster/api/probe/<cluster_name>',
                     '/cluster/api/add', '/cluster/api/edit', '/cluster/api/delete'):
            self.assertIn(rule, rules)


if __name__ == '__main__':
    unittest.main()
