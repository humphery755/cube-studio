"""sqllab 远程终止单元测试：query_exec 执行带标识与三引擎 kill。

运行：.venv/bin/python myapp/tests/utils/test_sqllab_kill.py
（myapp 侧用例需 .env.local：bash -c 'set -a; source .env.local; set +a; ...'）
"""
import importlib.util
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', '..', 'utils', 'sqllab', 'query_exec.py')


def load_module():
    # 纯函数模块按文件路径装载，不引入 myapp 包
    spec = importlib.util.spec_from_file_location('query_exec_kill', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RunQueryWithIdentTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()

    def _conn(self, ident_scalar):
        result = mock.Mock()
        result.scalar.return_value = ident_scalar
        conn = mock.Mock()
        conn.execute.return_value = result
        ctx = mock.MagicMock()
        ctx.__enter__.return_value = conn
        return conn, ctx

    def _engine_mock(self, dialect, ctx):
        ce = mock.Mock()
        ce.return_value.dialect.name = dialect
        ce.return_value.connect.return_value = ctx
        return ce

    def test_mysql_reports_conn_id_before_query(self):
        import pandas as pd
        df = pd.DataFrame({'a': [1]})
        conn, ctx = self._conn(123)
        captured = []
        with mock.patch.object(self.m, 'create_engine', self._engine_mock('mysql', ctx)), \
                mock.patch('pandas.read_sql_query', return_value=df):
            out = self.m.run_query_with_ident('mysql', 'mysql+pymysql://u:p@h/d', 'select 1 limit 1',
                                              on_ident=captured.append)
        self.assertEqual(captured, [{'engine': 'mysql', 'type': 'mysql_conn_id', 'value': 123}])
        self.assertIs(out is not None, True)

    def test_postgres_reports_backend_pid(self):
        conn, ctx = self._conn(456)
        captured = []
        with mock.patch.object(self.m, 'create_engine', self._engine_mock('postgresql', ctx)), \
                mock.patch('pandas.read_sql_query', return_value=None):
            self.m.run_query_with_ident('postgres', 'postgresql+psycopg2://u:p@h/d', 'select 1',
                                        on_ident=captured.append)
        self.assertEqual(captured, [{'engine': 'postgres', 'type': 'pg_pid', 'value': 456}])
        self.assertIn('pg_backend_pid()', conn.execute.call_args_list[0][0][0].text)

    def test_clickhouse_no_ident_callback(self):
        captured = []
        ctx = mock.MagicMock()
        with mock.patch.object(self.m, 'create_engine', self._engine_mock('clickhouse', ctx)), \
                mock.patch('pandas.read_sql_query', return_value=None):
            self.m.run_query_with_ident('clickhouse', 'clickhouse+native://u:p@h/d', 'select 1',
                                        on_ident=captured.append)
        self.assertEqual(captured, [])

    def test_on_ident_none_is_safe(self):
        ctx = mock.MagicMock()
        with mock.patch.object(self.m, 'create_engine', self._engine_mock('mysql', ctx)), \
                mock.patch('pandas.read_sql_query', return_value=None):
            self.m.run_query_with_ident('mysql', 'mysql+pymysql://u:p@h/d', 'select 1')


class KillQueryTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()

    def _run(self, engine, task_ctx):
        conn = mock.Mock()
        ctx = mock.MagicMock()
        ctx.__enter__.return_value = conn
        ce = mock.Mock()
        ce.return_value.connect.return_value = ctx
        with mock.patch.object(self.m, 'create_engine', ce):
            res = self.m.kill_query(engine, 'mysql+pymysql://u:p@h/d', task_ctx)
        return res, conn

    def test_mysql_kill_query_by_conn_id(self):
        res, conn = self._run('mysql', {'ident': {'engine': 'mysql', 'type': 'mysql_conn_id', 'value': 123},
                                        'qsql': 's', 'username': 'u', 'start_time': 't'})
        self.assertEqual(res['err_msg'], '')
        self.assertEqual(conn.execute.call_args_list[0][0][0].text, 'KILL QUERY 123')

    def test_postgres_cancel_backend(self):
        res, conn = self._run('postgres', {'ident': {'engine': 'postgres', 'type': 'pg_pid', 'value': 456},
                                            'qsql': 's', 'username': 'u', 'start_time': 't'})
        self.assertEqual(res['err_msg'], '')
        self.assertEqual(conn.execute.call_args_list[0][0][0].text, 'SELECT pg_cancel_backend(456)')

    def test_clickhouse_text_match_kill(self):
        res, conn = self._run('clickhouse', {'ident': None, 'qsql': 'select a from t',
                                             'username': 'u1', 'start_time': '2026-12-23 10:00:00'})
        sql = conn.execute.call_args_list[0][0][0].text
        self.assertEqual(res['err_msg'], '')
        self.assertIn('KILL QUERY WHERE', sql)
        self.assertIn("user='u1'", sql)
        self.assertIn("query LIKE 'select a from t%'", sql)
        self.assertIn("query_start_time > '2026-12-23 10:00:00'", sql)

    def test_mysql_without_ident_raises(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._run('mysql', {'ident': None, 'qsql': 's', 'username': 'u', 'start_time': 't'})
        self.assertIn('查询标识', str(ctx.exception))

    def test_unsupported_engine_returns_degradation_message(self):
        for engine in ('hive', 'presto', 'impala'):
            with mock.patch.object(self.m, 'create_engine'):
                res = self.m.kill_query(engine, 'hive://h:10000/default', {})
            self.assertEqual(res['err_msg'], '该引擎暂不支持远程终止')

    def test_unknown_engine_raises(self):
        with self.assertRaises(RuntimeError):
            self.m.kill_query('oracle', 'oracle://h/d', {})


if __name__ == '__main':
    unittest.main()
