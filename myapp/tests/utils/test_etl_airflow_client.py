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
from myapp.utils import etl_airflow_client as client


def make_pipeline(name='demo', nodes=None):
    """构造 ETL_Pipeline 替身：dag_json 与真实保存结构同构（节点key=任务名，upstream/task_id/task-config）"""
    return SimpleNamespace(
        name=name,
        workflow='airflow',
        dag_json=client.json_dumps(nodes or {}),
    )


TWO_NODES = {
    'extract': {'task_id': '11', 'upstream': [], 'task-config': {'crontab': '1 1 * * *'}},
    'load': {'task_id': '12', 'upstream': ['extract'], 'task-config': {}},
}


class TestDagId(unittest.TestCase):
    def test_dag_id_format(self):
        self.assertEqual(client.dag_id('demo', 'extract'), 'cs-demo-extract')


class TestRootTaskNames(unittest.TestCase):
    def test_roots(self):
        pipeline = make_pipeline(nodes=TWO_NODES)
        self.assertEqual(client.root_task_names(pipeline), ['extract'])

    def test_empty_dag_json(self):
        self.assertEqual(client.root_task_names(make_pipeline()), [])

    def test_invalid_dag_json(self):
        pipeline = SimpleNamespace(name='x', dag_json='not-json', workflow='airflow')
        with self.assertRaises(ValueError):
            client.root_task_names(pipeline)


class ConfSnapshot:
    """conf 快照恢复，避免用例间 AIRFLOW_* 污染（对齐 test_max_task_gpu 的 conf 快照模式）"""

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


class TestRequireAirflow(unittest.TestCase):
    def test_unconfigured_raises(self):
        with ConfSnapshot():
            conf.pop('AIRFLOW_HOST', None)
            env_backup = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith('AIRFLOW_')}
            try:
                with self.assertRaisesRegex(RuntimeError, 'AIRFLOW_HOST'):
                    client.require_airflow()
            finally:
                os.environ.update(env_backup)

    def test_configured_returns_host(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            self.assertEqual(client.require_airflow(), 'http://airflow.test:8080')


class TestSubmit(unittest.TestCase):
    def test_unconfigured_raises(self):
        with ConfSnapshot():
            conf.pop('AIRFLOW_HOST', None)
            env_backup = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith('AIRFLOW_')}
            try:
                with self.assertRaisesRegex(RuntimeError, 'AIRFLOW_HOST'):
                    client.submit(make_pipeline(nodes=TWO_NODES))
            finally:
                os.environ.update(env_backup)

    def test_triggers_every_task_dag_with_same_logical_date(self):
        """提交=立即运行整条流水线：全部任务 DAG 各触发一次 dagRun 且 logical_date 相同
        （下游 ExternalTaskSensor 默认等同 logical_date 串联；只触发根则下游永不跑——终审 #4）。"""
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes=TWO_NODES)
            with mock.patch.object(client, 'requests') as m_requests:
                m_requests.post.return_value = mock.Mock(status_code=200)
                dag_json, redirect = client.submit(pipeline)

            calls = m_requests.post.call_args_list
            self.assertEqual([c.args[0] for c in calls], [
                'http://airflow.test:8080/api/v1/dags/cs-demo-extract/dagRuns',
                'http://airflow.test:8080/api/v1/dags/cs-demo-load/dagRuns',
            ])
            dates = [c.kwargs['json'].get('logical_date') for c in calls]
            self.assertTrue(dates[0], 'logical_date 须为合法非空时刻')
            self.assertEqual(dates[0], dates[1], '全部 DAG 须共用同一 logical_date 供 sensor 对齐')
            self.assertEqual(dag_json, pipeline.dag_json)
            self.assertEqual(redirect, 'http://airflow.test:8080/tree?dag_id=cs-demo-extract')

    def test_submit_body_has_no_none_logical_date(self):
        """Airflow 2.9.3 对 logical_date:None 报 400（NoneType 不能转 PyString）——请求体禁带 None 值键。"""
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes=TWO_NODES)
            with mock.patch.object(client, 'requests') as m_requests:
                m_requests.post.return_value = mock.Mock(status_code=200)
                client.submit(pipeline)
                body = m_requests.post.call_args.kwargs.get('json')
                self.assertIsInstance(body, dict)
                for key, value in body.items():
                    self.assertIsNotNone(value, '请求体键 %s 携带 None 值' % key)

    def test_root_failure_raises_with_dag_id(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes={'only': {'task_id': '1', 'upstream': []}})
            with mock.patch.object(client, 'requests') as m_requests:
                m_requests.post.return_value = mock.Mock(status_code=500, text='boom')
                with self.assertRaisesRegex(RuntimeError, 'cs-demo-only'):
                    client.submit(pipeline)


class TestDelete(unittest.TestCase):
    def test_deletes_every_dag(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes=TWO_NODES)
            with mock.patch.object(client, 'requests') as m_requests:
                m_requests.delete.return_value = mock.Mock(status_code=204)
                client.delete(pipeline)

            urls = [c.args[0] for c in m_requests.delete.call_args_list]
            self.assertEqual(
                sorted(urls),
                ['http://airflow.test:8080/api/v1/dags/cs-demo-extract',
                 'http://airflow.test:8080/api/v1/dags/cs-demo-load'],
            )
            for c in m_requests.delete.call_args_list:
                self.assertEqual(c.kwargs.get('auth'), ('admin', 'secret'))

    def test_404_means_already_deleted_and_continues(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes=TWO_NODES)
            with mock.patch.object(client, 'requests') as m_requests:
                # 第一个任务 404（业务降级：远程已删），第二个 204
                m_requests.delete.side_effect = [mock.Mock(status_code=404), mock.Mock(status_code=204)]
                client.delete(pipeline)  # 不抛
            self.assertEqual(m_requests.delete.call_count, 2)

    def test_non_404_failure_raises(self):
        with ConfSnapshot() as snapshot:
            snapshot.configured()
            pipeline = make_pipeline(nodes={'only': {'task_id': '1', 'upstream': []}})
            with mock.patch.object(client, 'requests') as m_requests:
                m_requests.delete.return_value = mock.Mock(status_code=500, text='boom')
                with self.assertRaisesRegex(RuntimeError, 'cs-demo-only'):
                    client.delete(pipeline)


def _runs_response(runs):
    resp = mock.Mock()
    resp.status_code = 200
    resp.json.return_value = {'dag_runs': runs, 'total_entries': len(runs)}
    return resp


class TestDagRuns(unittest.TestCase):
    def test_merges_all_task_dags_with_task_name(self):
        p = make_pipeline(nodes=TWO_NODES)
        r1 = {'dag_run_id': 'run1', 'state': 'success', 'start_date': '2026-12-24T01:00:00+00:00',
              'end_date': '2026-12-24T01:01:00+00:00', 'external_trigger': True}
        r2 = {'dag_run_id': 'run2', 'state': 'running', 'start_date': '2026-12-24T02:00:00+00:00',
              'end_date': None, 'external_trigger': False}
        with mock.patch.object(client.requests, 'get',
                               side_effect=[_runs_response([r1]), _runs_response([r2])]) as get:
            runs = client.dag_runs(p)
        self.assertEqual(len(runs), 2)
        by_id = {r['dag_run_id']: r for r in runs}
        self.assertEqual(by_id['run1']['task_name'], 'extract')
        self.assertEqual(by_id['run1']['dag_id'], 'cs-demo-extract')
        self.assertEqual(by_id['run2']['task_name'], 'load')
        self.assertIn('/dags/cs-demo-load/grid?dag_run_id=run2', by_id['run2']['ui_url'])
        self.assertTrue(by_id['run1']['external_trigger'])
        self.assertIn('limit=20', get.call_args_list[0][0][0])

    def test_404_dag_skipped_others_kept(self):
        p = make_pipeline(nodes=TWO_NODES)
        missing = mock.Mock()
        missing.status_code = 404
        ok = _runs_response([{'dag_run_id': 'r', 'state': 'success', 'start_date': '2026-12-24T03:00:00+00:00',
                              'end_date': '2026-12-24T03:00:10+00:00', 'external_trigger': True}])
        with mock.patch.object(client.requests, 'get', side_effect=[missing, ok]):
            runs = client.dag_runs(p)
        self.assertEqual([r['dag_run_id'] for r in runs], ['r'])

    def test_connection_error_propagates(self):
        import requests as _r
        p = make_pipeline(nodes=TWO_NODES)
        with mock.patch.object(client.requests, 'get', side_effect=_r.ConnectionError('refused')):
            with self.assertRaises(_r.ConnectionError):
                client.dag_runs(p)

    def test_500_raises(self):
        p = make_pipeline(nodes=TWO_NODES)
        bad = mock.Mock()
        bad.status_code = 500
        bad.text = 'boom'
        with mock.patch.object(client.requests, 'get', return_value=bad):
            with self.assertRaisesRegex(RuntimeError, 'cs-demo'):
                client.dag_runs(p)


if __name__ == '__main__':
    unittest.main()
