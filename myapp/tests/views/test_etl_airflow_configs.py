import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_max_task_gpu.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder
from myapp.views.view_etl_pipeline import ETL_Pipeline_ModelView_Api


def _view():
    return next(v for v in appbuilder.baseviews if isinstance(v, ETL_Pipeline_ModelView_Api))


def _pipelines():
    return [
        SimpleNamespace(id=1, name='demo', workflow='airflow', dag_json='{"a": {}}', config='{}'),
        SimpleNamespace(id=2, name='other', workflow='dolphinscheduler', dag_json='{}', config='{}'),
    ]


class TestAirflowConfigs(unittest.TestCase):
    """工厂拉取源：只输出 airflow 引擎的流水行，字段契约稳定（Airflow 侧工厂依赖此结构）"""

    def _fetch(self, pipelines):
        view = _view()
        with app.test_request_context('/myapp/etl_pipeline_modelview/api/airflow/configs'):
            from flask import g
            # 端点是 admin 专用（含全量 shell 命令），用例前置须为 admin 登录态
            g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True)
            with mock.patch('myapp.views.view_etl_pipeline.db.session') as m_session:
                # mock 的是查询链：filter_by 在 SQL 侧过滤，all() 返回已过滤结果
                m_session.query.return_value.filter_by.return_value.all.return_value = pipelines
                ret = view.airflow_configs()
                m_session.query.return_value.filter_by.assert_called_once_with(workflow='airflow')
        return ret.get_json() if hasattr(ret, 'get_json') else ret

    def test_only_airflow_rows(self):
        # filter_by 断言已保证只取 airflow 引擎；此处验证替身数据仅 airflow 行的输出
        result = self._fetch([p for p in _pipelines() if p.workflow == 'airflow'])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['pipeline_id'], 1)

    def test_fields_contract(self):
        result = self._fetch(_pipelines())
        row = result[0]
        self.assertEqual(set(row.keys()), {'pipeline_id', 'pipeline_name', 'workflow', 'dag_json', 'config'})
        self.assertEqual(row['pipeline_name'], 'demo')
        self.assertEqual(row['workflow'], 'airflow')
        self.assertEqual(row['dag_json'], '{"a": {}}')


if __name__ == '__main__':
    unittest.main()
