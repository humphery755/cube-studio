import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_max_task_gpu.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.views.view_etl_pipeline_airflow import AIRFLOW_ETL_PIPELINE


def make_pipeline(name='demo', nodes=None):
    import json
    return SimpleNamespace(
        id=1,
        name=name,
        workflow='airflow',
        dag_json=json.dumps(nodes or {}, ensure_ascii=False),
    )


TWO_NODES = {
    'extract': {'task_id': '11', 'upstream': [], 'task-config': {}},
    'load': {'task_id': '12', 'upstream': ['extract'], 'task-config': {}},
}


class ConfSnapshot:
    def __init__(self):
        self._old = {k: conf.get(k) for k in ('AIRFLOW_HOST', 'AIRFLOW_USER', 'AIRFLOW_PASSWD')}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for k, v in self._old.items():
            if v is None:
                conf.pop(k, None)
            else:
                conf[k] = v
        return False

    def configured(self, host='http://airflow.test:8080'):
        conf['AIRFLOW_HOST'] = host
        conf['AIRFLOW_USER'] = 'admin'
        conf['AIRFLOW_PASSWD'] = 'secret'


class TestRunButtonAirflowGate(unittest.TestCase):
    """未接入 Airflow（AIRFLOW_HOST 空）时提交按钮不渲染——无后端不提供假入口"""

    def test_no_button_when_unconfigured(self):
        with ConfSnapshot():
            conf.pop('AIRFLOW_HOST', None)
            engine = AIRFLOW_ETL_PIPELINE(make_pipeline(nodes=TWO_NODES))
            self.assertEqual(engine.pipeline_run_button(), [])

    def test_button_when_configured(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            engine = AIRFLOW_ETL_PIPELINE(make_pipeline(nodes=TWO_NODES))
            buttons = engine.pipeline_run_button()
            self.assertEqual(len(buttons), 1)
            self.assertEqual(buttons[0]['name'], '提交')


class TestEngineDelegation(unittest.TestCase):
    """submit/delete 委托 REST 客户端（本层不再有空壳假实现）"""

    def test_submit_delegates_to_client(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes=TWO_NODES)
            engine = AIRFLOW_ETL_PIPELINE(pipeline)
            with mock.patch('myapp.views.view_etl_pipeline_airflow.airflow_client') as m_client:
                m_client.submit.return_value = (pipeline.dag_json, 'http://airflow.test:8080/tree?dag_id=cs-demo-extract')
                result = engine.submit_pipeline()
            m_client.submit.assert_called_once_with(pipeline)
            self.assertEqual(result, (pipeline.dag_json, 'http://airflow.test:8080/tree?dag_id=cs-demo-extract'))

    def test_delete_delegates_to_client(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes=TWO_NODES)
            engine = AIRFLOW_ETL_PIPELINE(pipeline)
            with mock.patch('myapp.views.view_etl_pipeline_airflow.airflow_client') as m_client:
                engine.delete_pipeline()
            m_client.delete.assert_called_once_with(pipeline)


class TestHostFromConf(unittest.TestCase):
    def test_default_host_from_conf(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            engine = AIRFLOW_ETL_PIPELINE(make_pipeline(nodes=TWO_NODES))
            self.assertEqual(engine.host, 'http://airflow.test:8080')

    def test_explicit_host_wins(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            engine = AIRFLOW_ETL_PIPELINE(make_pipeline(nodes=TWO_NODES), host='http://other:8080')
            self.assertEqual(engine.host, 'http://other:8080')


if __name__ == '__main__':
    unittest.main()
