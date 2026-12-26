# G1-4 项目组能力增强：expand.org 多值、Project_User.org 进表单、用户删除校验
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from unittest import mock


class TestProjectOrgMultiValue(unittest.TestCase):
    """expand.org 单值→列表：node_selector 拼 org=a,b → core org in (a,b)。"""

    def _project(self, expand):
        from myapp.models.model_team import Project
        p = Project()
        p.expand = __import__('json').dumps(expand)
        return p

    def test_string_multi_org_produces_org_in(self):
        p = self._project({'org': 'a,b'})
        ns = p.node_selector
        self.assertIn('org=a,b', ns)
        from myapp.utils.core import get_node_selector
        nodeSel, nodeAff = get_node_selector(ns)
        self.assertEqual(nodeSel, {})
        expr = nodeAff['requiredDuringSchedulingIgnoredDuringExecution']['nodeSelectorTerms'][0]['matchExpressions'][0]
        self.assertEqual(expr['key'], 'org')
        self.assertEqual(expr['operator'], 'In')
        self.assertEqual(expr['values'], ['a', 'b'])

    def test_list_org_normalized_to_in(self):
        # expand.org 直接存 list：node_selector 与 org 属性都归一成逗号串，调度仍是 org in (a,b)
        p = self._project({'org': ['a', 'b']})
        self.assertEqual(p.org, 'a,b')
        ns = p.node_selector
        self.assertIn('org=a,b', ns)

    def test_single_org_backward_compatible(self):
        # 单值原语义不变：org=public 走普通 nodeSelector，非 nodeAffinity
        from myapp.utils.core import get_node_selector
        p = self._project({'org': 'public'})
        nodeSel, nodeAff = get_node_selector(p.node_selector)
        self.assertEqual(nodeSel, {'org': 'public'})
        self.assertEqual(nodeAff, {})


class TestProjectUserOrgForm(unittest.TestCase):
    """Project_User.org 进 add/edit 表单。"""

    def test_add_edit_columns_include_org(self):
        from myapp.views.view_team import Project_User_ModelView_Base
        self.assertIn('org', Project_User_ModelView_Base.add_columns)
        self.assertIn('org', Project_User_ModelView_Base.edit_columns)

    def test_add_form_extra_fields_has_org(self):
        from myapp.views.view_team import Project_User_ModelView_Base
        self.assertIn('org', Project_User_ModelView_Base.add_form_extra_fields)
        self.assertIn('org', Project_User_ModelView_Base.edit_form_extra_fields)


class TestUserDeleteValidation(unittest.TestCase):
    """User 视图补 can_delete + 删除校验：在跑归属拒绝；无归属可删（历史置空保留 + 级联删 project_user）。"""

    def _fake_q(self, rows_by_model):
        from myapp.models.model_notebook import Notebook
        from myapp.models.model_job import Task
        from myapp.models.model_serving import InferenceService, Service

        def side_effect(model):
            q = mock.Mock()
            q.filter_by.return_value.all.return_value = rows_by_model.get(model, [])
            return q
        return side_effect

    def test_can_delete_in_base_permissions(self):
        from myapp.views.view_user_role import User_ModelView_Api
        self.assertIn('can_delete', User_ModelView_Api.base_permissions)

    def test_running_resources_detected(self):
        from myapp.models.model_notebook import Notebook
        from myapp.models.model_job import Task
        from myapp.models.model_serving import InferenceService, Service
        from myapp.views import view_user_role as vur
        task = mock.Mock(id=1, status='Running')
        nb = mock.Mock(id=2, expand='{"status":"online"}')
        inf = mock.Mock(id=3, model_status='online')
        ser = mock.Mock(id=4, expand='{"status":"online"}')
        rows = {Task: [task], Notebook: [nb], InferenceService: [inf], Service: [ser]}
        with mock.patch('myapp.views.view_user_role.db') as dbm:
            dbm.session.query.side_effect = self._fake_q(rows)
            got = vur._user_running_resources(9)
        self.assertTrue(any('task' in x for x in got))
        self.assertTrue(any('notebook' in x for x in got))
        self.assertTrue(any('inference' in x for x in got))
        self.assertTrue(any('service' in x for x in got))

    def test_no_running_resources_allows_delete(self):
        from myapp.models.model_notebook import Notebook
        from myapp.models.model_job import Task
        from myapp.models.model_serving import InferenceService, Service
        from myapp.views import view_user_role as vur
        task = mock.Mock(id=1, status='succeeded')      # 终态
        nb = mock.Mock(id=2, expand='{"status":"Stopped"}')
        inf = mock.Mock(id=3, model_status='offline')
        ser = mock.Mock(id=4, expand='{}')
        rows = {Task: [task], Notebook: [nb], InferenceService: [inf], Service: [ser]}
        with mock.patch('myapp.views.view_user_role.db') as dbm:
            dbm.session.query.side_effect = self._fake_q(rows)
            self.assertEqual(vur._user_running_resources(9), [])

    def test_pre_delete_rejects_running(self):
        from myapp.exceptions import MyappException
        from myapp.views import view_user_role as vur
        with mock.patch('myapp.views.view_user_role._user_running_resources', return_value=['task:1']), \
             mock.patch('myapp.views.view_user_role._null_user_references') as null:
            user = mock.Mock(id=9)
            with self.assertRaises(MyappException):
                vur.User_ModelView_Api.pre_delete(None, user)
            null.assert_not_called()   # 拒绝时不清理

    def test_pre_delete_null_refs_when_no_running(self):
        from myapp.views import view_user_role as vur
        with mock.patch('myapp.views.view_user_role._user_running_resources', return_value=[]), \
             mock.patch('myapp.views.view_user_role._null_user_references') as null:
            user = mock.Mock(id=9)
            vur.User_ModelView_Api.pre_delete(None, user)
            null.assert_called_once_with(9)

    def test_null_user_references_deletes_project_user(self):
        # 无归属删除：project_user 行删除（级联）
        from myapp.models.model_team import Project_User
        from myapp.views import view_user_role as vur
        with mock.patch('myapp.views.view_user_role.db') as dbm:
            dbm.metadata.tables = {}   # 无 ab_user 引用列需处理
            vur._null_user_references(9)
            called_models = [c.args[0] for c in dbm.session.query.call_args_list]
            self.assertIn(Project_User, called_models)
            # project_user 的删除是 delete 语义（非置空）
            dbm.session.query(Project_User).filter_by.return_value.delete.assert_called()

    def test_null_user_references_nulls_ab_user_fk_columns(self):
        # created_by/changed_by 引用 ab_user 的可空列置空保留（历史数据不丢）
        from myapp.views import view_user_role as vur
        # 伪造一张引用 ab_user 的可空外键列的表元数据
        fake_table = mock.Mock(name='fake_tbl')
        fake_col = mock.Mock()
        fake_fk = mock.Mock()
        fake_fk.column.table.name = 'ab_user'
        fake_col.foreign_keys = [fake_fk]
        fake_col.nullable = True
        fake_table.columns = [fake_col]
        with mock.patch('myapp.views.view_user_role.db') as dbm:
            dbm.metadata.tables = {'fake_tbl': fake_table}
            vur._null_user_references(9)
            # 对可空外键列执行 update 置空
            fake_table.update.return_value.where.assert_called_once()
            fake_table.update.return_value.where.return_value.values.assert_called_once()


if __name__ == '__main__':
    unittest.main()