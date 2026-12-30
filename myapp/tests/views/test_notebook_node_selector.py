import os
import sys
import json
import unittest
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_node.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock
from flask import g
from myapp import app, conf
from myapp.models.model_notebook import Notebook
from myapp.models.model_team import Project


class TestNotebookUserNodeSelector(unittest.TestCase):

    def _mk(self, user_sel='', project_sel='org=ai;notebook=true', gpu='0'):
        nb = Notebook()
        nb.node_selector = user_sel
        nb.resource_gpu = gpu
        nb.project = SimpleNamespace(node_selector=project_sel)
        return nb

    def test_user_selector_merged_with_project_as_intersection(self):
        # 用户填写的标签与项目组约束取交集（两者都须满足）
        nb = self._mk(user_sel='region=bj')
        s = nb.get_node_selector()
        self.assertIn('region=bj', s)
        self.assertIn('org=ai', s)
        self.assertIn('notebook=true', s)

    def test_empty_user_selector_falls_back_to_platform(self):
        nb = self._mk(user_sel='')
        s = nb.get_node_selector()
        self.assertNotIn('region', s)
        self.assertIn('org=ai', s)

    def test_gpu_flip_applies_to_merged_selector(self):
        nb = self._mk(user_sel='region=bj', gpu='1')
        s = nb.get_node_selector()
        self.assertIn('gpu=true', s)
        self.assertIn('org=ai', s)

    def test_no_project_selector_guard(self):
        nb = Notebook()
        nb.node_selector = 'region=bj'
        nb.resource_gpu = '0'
        nb.project = None
        s = nb.get_node_selector()
        self.assertIn('region=bj', s)


class TestNotebookFormNodeSelector(unittest.TestCase):

    def test_set_column_exposes_node_selector_in_add_and_edit(self):
        from myapp.views.view_notebook import Notebook_ModelView_Api
        v = Notebook_ModelView_Api()
        fake_user = SimpleNamespace(username='humphery', id=1,
                                    is_admin=lambda: False, is_authenticated=True)
        with app.test_request_context('/'), \
             mock.patch.object(conf, 'get', side_effect=lambda k, d=None: {
                 'NOTEBOOK_IMAGES': [['img/cpu', 'jupyter（cpu）']],
             }.get(k, d)):
            g.user = fake_user
            v.pre_add_web()
        self.assertIn('node_selector', v.add_columns)
        self.assertIn('node_selector', v.edit_columns)

    def test_model_schema_covers_dynamic_columns(self):
        # 回归：schema 在启动时按类级列构建，set_column 动态加的列必须在 schema 中（否则 _info KeyError）
        from myapp.views.view_notebook import Notebook_ModelView_Api, Notebook_ModelView_SDK_Api
        fake_user = SimpleNamespace(username='humphery', id=1,
                                    is_admin=lambda: False, is_authenticated=True)
        for cls in (Notebook_ModelView_Api, Notebook_ModelView_SDK_Api):
            v = cls()
            v._init_model_schemas()
            with app.test_request_context('/'), \
                 mock.patch.object(conf, 'get', side_effect=lambda k, d=None: {
                     'NOTEBOOK_IMAGES': [['img/cpu', 'jupyter（cpu）']],
                 }.get(k, d)):
                g.user = fake_user
                v.pre_add_web()
            for col in v.add_columns:
                self.assertIn(col, v.add_model_schema.fields,
                              '%s add schema 缺列 %s' % (cls.__name__, col))
            for col in v.edit_columns:
                self.assertIn(col, v.edit_model_schema.fields,
                              '%s edit schema 缺列 %s' % (cls.__name__, col))
        for cls in (Notebook_ModelView_Api, Notebook_ModelView_SDK_Api):
            self.assertIn('node_selector', cls.show_columns)
            self.assertIn('resource_rdma', cls.show_columns)


class TestProjectGroupNodeSelector(unittest.TestCase):

    def test_org_expand_columns_exposes_node_selector(self):
        from myapp.views.view_team import Project_ModelView_org_Api
        self.assertIn('node_selector', Project_ModelView_org_Api.expand_columns['expand'])

    def test_machine_selection_persists_to_project_node_selector_wire(self):
        # expand_columns 字段经 to_expand 写入 project.expand['node_selector']，Project.node_selector 读取为调度串
        p = Project()
        p.expand = json.dumps({'node_selector': 'region=bj;notebook=true', 'org': 'ai'})
        self.assertIn('region=bj', p.node_selector)
        self.assertIn('notebook=true', p.node_selector)


if __name__ == '__main__':
    unittest.main()