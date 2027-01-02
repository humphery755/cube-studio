import json
import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_pipeline_priority.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from types import SimpleNamespace
from unittest import mock

from flask import g
from myapp import app, appbuilder
from myapp.exceptions import MyappException
from myapp.views.view_pipeline import Pipeline_ModelView_Base, _pipeline_immutable


def _pipeline(parameter, expand='[]'):
    return SimpleNamespace(parameter=parameter, expand=expand)


def _mk_user(is_admin=False):
    return SimpleNamespace(username='u', is_admin=lambda: bool(is_admin))


def _mk_view():
    from myapp.views.view_pipeline_immutable import Pipeline_Immutable_ModelView_Api
    return next(v for v in appbuilder.baseviews if isinstance(v, Pipeline_Immutable_ModelView_Api))


def _mk_view_base():
    return next(v for v in appbuilder.baseviews
                if isinstance(v, Pipeline_ModelView_Base) and v.__class__.route_base == '/pipeline_modelview/api')


class TestImmutableFlag(unittest.TestCase):

    def test_true_string_and_bool(self):
        self.assertTrue(_pipeline_immutable(_pipeline(json.dumps({"immutable": "true"}))))
        self.assertTrue(_pipeline_immutable(_pipeline(json.dumps({"immutable": True}))))
        self.assertTrue(_pipeline_immutable(_pipeline('{"immutable":"true"}')))   # 紧凑序列化
        self.assertTrue(_pipeline_immutable(_pipeline(json.dumps({"demo": "true", "immutable": "true"}))))

    def test_false_missing_invalid(self):
        self.assertFalse(_pipeline_immutable(_pipeline(json.dumps({"immutable": "false"}))))
        self.assertFalse(_pipeline_immutable(_pipeline('{}')))
        self.assertFalse(_pipeline_immutable(_pipeline(None)))
        self.assertFalse(_pipeline_immutable(_pipeline('not json')))
        self.assertFalse(_pipeline_immutable(_pipeline('[]')))  # expand 是列表结构，parameter 才承载标志


class TestImmutableGuards(unittest.TestCase):
    """固化任务流编辑/删除对非 admin 显式拒绝，admin 可维护。"""

    def _item(self, immutable=True):
        parameter = json.dumps({"immutable": "true"}) if immutable else '{}'
        return SimpleNamespace(name='p', describe='d', parameter=parameter,
                               project=SimpleNamespace(pipeline_namespace='ns'),
                               parallelism=1, priority='high',
                               id=0, get_workflow=lambda: [], get_tasks=lambda: [])

    def test_update_req_denied_for_non_admin(self):
        view = _mk_view_base()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=False)
            with self.assertRaises(MyappException):
                view.pre_update_req(src_item=self._item(True), req_json={'priority': 'high',
                                                                         'expand': '{}'})
            # 非固化不受影响
            view.pre_update_req(src_item=self._item(False), req_json={'priority': 'high',
                                                                      'expand': '{}'})

    def test_update_req_allowed_for_admin(self):
        view = _mk_view_base()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=True)
            view.pre_update_req(src_item=self._item(True), req_json={'priority': 'high',
                                                                     'expand': '{}'})

    def test_delete_denied_for_non_admin(self):
        view = _mk_view_base()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=False)
            with self.assertRaises(MyappException):
                view.pre_delete(self._item(True))
            # 非固化可删
            view.pre_delete(self._item(False))

    def test_delete_allowed_for_admin(self):
        view = _mk_view_base()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=True)
            view.pre_delete(self._item(True))


class TestImmutableFreezeAction(unittest.TestCase):
    """固化/解除固化：admin 设置标志；非 admin 拒绝。"""

    def _pipeline_row(self):
        return SimpleNamespace(parameter='{}')

    def test_admin_freeze_sets_flag(self):
        view = _mk_view_base()
        p = self._pipeline_row()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=True)
            view.make_immutable([p])
        self.assertIn('"immutable"', p.parameter)

    def test_non_admin_freeze_rejected(self):
        view = _mk_view_base()
        p = self._pipeline_row()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=False)
            ret = view.make_immutable([p])
        self.assertEqual(p.parameter, '{}')  # 未变更（非 admin 拒绝）
        self.assertIn('仅管理员', ret.get_json()['message'])

    def test_admin_unfreeze_removes_flag(self):
        view = _mk_view_base()
        p = SimpleNamespace(parameter=json.dumps({"immutable": "true"}))
        with app.app_context(), app.test_request_context():
            g.user = _mk_user(is_admin=True)
            view.unfreeze_immutable([p])
        self.assertNotIn('immutable', json.loads(p.parameter))


class TestImmutableView(unittest.TestCase):
    """固化列表视图：只读（新增/编辑/删除显式拒绝）。"""

    @classmethod
    def setUpClass(cls):
        cls.view = _mk_view()

    def test_route_base(self):
        self.assertEqual(self.view.route_base, '/pipeline_immutable_modelview/api')

    def test_base_permissions_readonly(self):
        self.assertEqual(sorted(self.view.base_permissions), ['can_list', 'can_show'])

    def test_add_rejected(self):
        with self.assertRaises(MyappException):
            self.view.pre_add_req()

    def test_update_rejected(self):
        with self.assertRaises(MyappException):
            self.view.pre_update_req()

    def test_delete_rejected(self):
        with self.assertRaises(MyappException):
            self.view.pre_delete(_pipeline('{}'))

    def test_muldelete_rejected(self):
        with self.assertRaises(MyappException):
            self.view.muldelete([_pipeline('{}')])

    def test_immutable_menu_present(self):
        # 任务流组「固化任务流」菜单已注册
        from myapp.views.home import Myapp
        home = next(v for v in appbuilder.baseviews if isinstance(v, Myapp))
        with app.test_request_context('/myapp/menu'):
            ret = home.menu()
            body = ret.get_json() if hasattr(ret, 'get_json') else ret

            def find(entries, name):
                for e in entries:
                    if e.get('name') == name:
                        return e
                    r = find(e.get('children', []), name)
                    if r is not None:
                        return r
                return None

            item = find(body, 'pipeline_immutable')
        self.assertIsNotNone(item)
        self.assertEqual(item['url'], '/pipeline_immutable_modelview/api/')


if __name__ == '__main__':
    unittest.main()