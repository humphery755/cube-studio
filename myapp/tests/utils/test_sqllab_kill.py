"""sqllab 远程终止单元测试：query_exec 执行带标识与三引擎 kill。

运行：.venv/bin/python -m unittest discover -s myapp/tests/utils -p test_sqllab_kill.py
（myapp 侧用例需 .env.local：bash -c 'set -a; source .env.local; set +a; ...'）
"""
import datetime
import importlib.util
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', '..', 'utils', 'sqllab', 'query_exec.py')

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.utils.sqllab import base_impl


def load_module():
    # 纯函数模块按文件路径装载，不引入 myapp 包
    spec = importlib.util.spec_from_file_location('query_exec_kill', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def create_query(status='INIT', expand='{}', engine='mysql', err_msg=None, qsql='select 1 as a limit 1'):
    q = Sqllab_Query(
        submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        engine_arg1=engine, engine_arg2=os.environ.get('MYSQL_SERVICE', ''),
        qsql=qsql, username='admin', status=status, expand=expand,
        err_msg=err_msg)
    db.session.add(q)
    db.session.commit()
    return q.id


def refresh_query(qid):
    # 独立 session 提交后先 rollback 结束快照事务再读（同 phase1_sqllab_check）
    db.session.rollback()
    db.session.expire_all()
    return db.session.query(Sqllab_Query).filter_by(id=qid).first()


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

    def test_clickhouse_like_escapes_special_chars(self):
        # qsql 按 LIKE 模式转义（\ % _ + 单引号双写），防误杀（% 扩大命中面）与
        # 零匹配假成功（尾部 \ 吃掉拼接的 % 通配符）；username 是等值匹配只双写单引号
        res, conn = self._run('clickhouse', {'ident': None, 'qsql': 'select a%b_c from t',
                                             'username': 'u1', 'start_time': 't'})
        self.assertEqual(res['err_msg'], '')
        self.assertIn(r"query LIKE 'select a\%b\_c from t%'", conn.execute.call_args_list[0][0][0].text)

        res, conn = self._run('clickhouse', {'ident': None, 'qsql': 'select x from t\\',
                                             'username': 'u1', 'start_time': 't'})
        self.assertIn(r"query LIKE 'select x from t\\%'", conn.execute.call_args_list[0][0][0].text)

        res, conn = self._run('clickhouse', {'ident': None, "qsql": "select 'a' from t",
                                             'username': 'u1', 'start_time': 't'})
        self.assertIn(r"query LIKE 'select ''a'' from t%'", conn.execute.call_args_list[0][0][0].text)

        res, conn = self._run('clickhouse', {'ident': None, 'qsql': 's',
                                              'username': "a'b%c", 'start_time': 't'})
        self.assertIn(r"user='a''b%c'", conn.execute.call_args_list[0][0][0].text)

    def test_clickhouse_zero_match_returns_error_not_fake_success(self):
        # KILL QUERY WHERE 零命中不报错：必须显式 err_msg，不许 err_msg='' 的假成功
        conn = mock.Mock()
        result = mock.Mock()
        result.scalar.return_value = 0
        conn.execute.return_value = result
        ctx = mock.MagicMock()
        ctx.__enter__.return_value = conn
        ce = mock.Mock()
        ce.return_value.connect.return_value = ctx
        with mock.patch.object(self.m, 'create_engine', ce):
            res = self.m.kill_query('clickhouse', 'clickhouse+native://u:p@h/d',
                                    {'ident': None, 'qsql': 'select a', 'username': 'u', 'start_time': 't'})
        self.assertIn('未匹配', res['err_msg'])

    def test_clickhouse_positive_kill_count_succeeds(self):
        conn = mock.Mock()
        result = mock.Mock()
        result.scalar.return_value = 2
        conn.execute.return_value = result
        ctx = mock.MagicMock()
        ctx.__enter__.return_value = conn
        ce = mock.Mock()
        ce.return_value.connect.return_value = ctx
        with mock.patch.object(self.m, 'create_engine', ce):
            res = self.m.kill_query('clickhouse', 'clickhouse+native://u:p@h/d',
                                    {'ident': None, 'qsql': 'select a', 'username': 'u', 'start_time': 't'})
        self.assertEqual(res['err_msg'], '')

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


class HandleTaskGuardTest(unittest.TestCase):
    def tearDown(self):
        db.session.rollback()

    def _cleanup(self, qid):
        db.session.query(Sqllab_Query).filter(Sqllab_Query.id == qid).delete()
        db.session.commit()

    def test_running_persists_ident_and_succeeds(self):
        import pandas as pd
        qid = create_query()

        def fake_run(engine_label, engine_uri, sql, on_ident=None):
            if on_ident:
                on_ident({'engine': 'mysql', 'type': 'mysql_conn_id', 'value': 777})
            return pd.DataFrame({'a': [1]})

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=fake_run):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'success')
            self.assertEqual(json.loads(q.expand)['engine_query_ident']['value'], 777)
        finally:
            self._cleanup(qid)

    def test_stopped_task_not_executed(self):
        qid = create_query(status='failure', expand='{"stopped_by": "admin"}',
                           err_msg='任务在排队中被用户终止')

        def boom(*a, **k):
            raise AssertionError('已终态任务不应再执行查询')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=boom):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')  # 保持 stop 标记的终态与文案
            self.assertEqual(q.err_msg, '任务在排队中被用户终止')
        finally:
            self._cleanup(qid)

    def test_uppercase_limit_accepted(self):
        # BUG-001 回归：limit 校验为大小写不敏感词边界匹配，大写 LIMIT 放行
        import pandas as pd
        qid = create_query(qsql='SELECT 1 AS a LIMIT 10')
        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident',
                                   return_value=pd.DataFrame({'a': [1]})):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'success')
            self.assertNotIn('limit', (q.err_msg or ''))
        finally:
            self._cleanup(qid)

    def test_mixed_case_limit_accepted(self):
        import pandas as pd
        qid = create_query(qsql='Select 1 as a Limit 3')
        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident',
                                   return_value=pd.DataFrame({'a': [1]})):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'success')
        finally:
            self._cleanup(qid)

    def test_word_boundary_limit_only_matches_clause(self):
        # limit_table 是表名不是 limit 子句：不得因此放行无 limit 的查询
        import pandas as pd
        qid = create_query(qsql='SELECT * FROM limit_table')
        executed = []

        def fake_run(engine_label, engine_uri, sql, on_ident=None):
            executed.append(sql)
            return pd.DataFrame({'a': [1]})

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=fake_run):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(executed, [])
            self.assertEqual(q.status, 'failure')
            self.assertIn('查询sql必须包含limit', q.err_msg)
        finally:
            self._cleanup(qid)

    def test_missing_limit_rejected(self):
        qid = create_query(qsql='SELECT 1 AS a')

        def boom(*a, **k):
            raise AssertionError('无 limit 的查询不应被执行')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=boom):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')
            self.assertIn('查询sql必须包含limit', q.err_msg)
        finally:
            self._cleanup(qid)

    def test_interrupted_query_keeps_stop_message(self):
        qid = create_query(status='running', expand='{"stopped_by": "admin"}')

        def interrupted(*a, **k):
            raise RuntimeError('Query execution was interrupted')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=interrupted):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')
            self.assertIn('查询被用户远程终止', q.err_msg)
            self.assertNotIn('Traceback', q.err_msg or '')
        finally:
            self._cleanup(qid)

    def test_failure_without_stop_keeps_traceback(self):
        qid = create_query(status='running', expand='{}')

        def broken(*a, **k):
            raise RuntimeError('connect refused')

        with app.test_request_context():
            with mock.patch.object(base_impl, 'run_query_with_ident', side_effect=broken):
                base_impl.handle_task(qid, username='admin')
        q = refresh_query(qid)
        try:
            self.assertEqual(q.status, 'failure')
            self.assertIn('connect refused', q.err_msg)
        finally:
            self._cleanup(qid)


class StopFlowTest(unittest.TestCase):
    def tearDown(self):
        db.session.rollback()

    def _cleanup(self, qid):
        db.session.query(Sqllab_Query).filter(Sqllab_Query.id == qid).delete()
        db.session.commit()

    def _user(self, name, admin=False):
        # id 给整型：AuditMixinNullable 提交时把 g.user.id 写入 changed_by_fk
        return mock.Mock(username=name, id=1, **{'is_admin.return_value': admin})

    def _stop(self, qid, user):
        from myapp.utils.sqllab.base_impl import Base_Impl
        with app.test_request_context():
            from flask import g
            g.user = user
            return Base_Impl().stop(qid)

    def test_no_permission_for_stranger(self):
        qid = create_query(status='running')
        res = self._stop(qid, self._user('stranger'))
        try:
            self.assertEqual(res['err_msg'], 'no permission')
        finally:
            self._cleanup(qid)

    def test_terminal_task_rejected(self):
        qid = create_query(status='success')
        res = self._stop(qid, self._user('admin', admin=True))
        try:
            self.assertIn('任务已结束', res['err_msg'])
        finally:
            self._cleanup(qid)

    def test_init_task_cancelled_without_kill(self):
        qid = create_query(status='INIT')
        with mock.patch.object(base_impl, 'kill_query') as kk:
            res = self._stop(qid, self._user('admin', admin=True))
            kk.assert_not_called()
        q = refresh_query(qid)
        try:
            self.assertEqual(res['err_msg'], '')
            self.assertEqual(q.status, 'failure')
            self.assertIn('排队', q.err_msg)
            self.assertEqual(json.loads(q.expand)['stopped_by'], 'admin')
        finally:
            self._cleanup(qid)

    def test_running_mysql_task_killed(self):
        ident = '{"engine_query_ident": {"engine": "mysql", "type": "mysql_conn_id", "value": 999}}'
        qid = create_query(status='running', expand=ident)
        with mock.patch.object(base_impl, 'kill_query',
                               return_value={'err_msg': '', 'kill_sql': 'KILL QUERY 999'}) as kk:
            res = self._stop(qid, self._user('admin', admin=True))
            task_ctx = kk.call_args_list[0][0][2]
        q = refresh_query(qid)
        try:
            self.assertEqual(res['err_msg'], '')
            self.assertEqual(q.status, 'failure')
            self.assertIn('查询被用户远程终止', q.err_msg)
            self.assertEqual(task_ctx['ident']['value'], 999)
            self.assertEqual(task_ctx['qsql'], 'select 1 as a limit 1')
            self.assertTrue(q.end_time)
        finally:
            self._cleanup(qid)

    def test_running_clickhouse_killed_without_ident(self):
        qid = create_query(status='running', engine='clickhouse', expand='{}')
        with mock.patch.object(base_impl, 'kill_query', return_value={'err_msg': ''}) as kk:
            self._stop(qid, self._user('admin', admin=True))
            task_ctx = kk.call_args_list[0][0][2]
        try:
            self.assertIsNone(task_ctx['ident'])
        finally:
            self._cleanup(qid)

    def test_kill_system_error_propagates(self):
        ident = '{"engine_query_ident": {"engine": "mysql", "type": "mysql_conn_id", "value": 999}}'
        qid = create_query(status='running', expand=ident)
        with mock.patch.object(base_impl, 'kill_query', side_effect=RuntimeError('connection lost')):
            with self.assertRaises(RuntimeError):
                self._stop(qid, self._user('admin', admin=True))
        self._cleanup(qid)


if __name__ == '__main__':
    unittest.main()
