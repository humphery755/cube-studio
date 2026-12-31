"""sqllab 结果接口测试（BUG-018）：缺结果文件明确报错且不泄露 traceback；任务状态读取不吞系统错误。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_sqllab_result.py'
"""
import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.utils.sqllab.base_impl import Base_Impl
from myapp.views.view_sqllab import Sqllab_Query_View

RESULT_DIR = '/data/k8s/kubeflow/global/sqllab/result'


class SqllabResultTest(unittest.TestCase):
    def setUp(self):
        self.qid = None

    def tearDown(self):
        db.session.rollback()
        if self.qid:
            db.session.query(Sqllab_Query).filter(Sqllab_Query.id == self.qid).delete()
            db.session.commit()
            path = os.path.join(RESULT_DIR, '%s.csv' % self.qid)
            if os.path.exists(path):
                os.remove(path)

    def _create_query(self, status='success'):
        q = Sqllab_Query(
            submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            engine_arg1='mysql', engine_arg2='', qsql='select 1 as a limit 1',
            username='admin', status=status, expand='{}')
        db.session.add(q)
        db.session.commit()
        self.qid = q.id
        return q.id

    def _write_result(self, qid):
        os.makedirs(RESULT_DIR, exist_ok=True)
        with open(os.path.join(RESULT_DIR, '%s.csv' % qid), 'w', encoding='utf-8-sig') as f:
            f.write('a,b\n1,x\n2,y\n')

    def test_result_success_returns_rows(self):
        qid = self._create_query()
        self._write_result(qid)
        with app.test_request_context('/idex/result/%s' % qid):
            res = Sqllab_Query_View().get_result(qid)
        self.assertEqual(res['err_msg'], '')
        self.assertEqual(res['result'][0], ['a', 'b'])
        self.assertEqual(res['result'][1], [1, 'x'])

    def test_missing_result_file_returns_readable_404_without_traceback(self):
        qid = self._create_query()
        with app.test_request_context('/idex/result/%s' % qid):
            res = Sqllab_Query_View().get_result(qid)
        self.assertEqual(res.status_code, 404)
        body = res.get_json()
        self.assertIn('结果文件不存在', body['err_msg'])
        self.assertNotIn('Traceback', str(body))

    def test_base_get_result_missing_file_raises_clean_error(self):
        qid = self._create_query()
        with self.assertRaises(FileNotFoundError) as ctx:
            Base_Impl().get_result(qid)
        self.assertIn('结果文件不存在', str(ctx.exception))
        self.assertNotIn('Traceback', str(ctx.exception))

    def test_check_task_status_returns_state_for_existing_task(self):
        qid = self._create_query(status='success')
        res = Base_Impl().check_task_status(qid)
        self.assertEqual(res['state'], 'success')
        self.assertIn('stage', res)

    def test_check_task_status_propagates_system_error(self):
        # DB 故障是系统错误，不得伪装成业务 failure 并把 traceback 回传给前端
        qid = self._create_query()
        with mock.patch('myapp.utils.sqllab.base_impl.session_scope',
                        side_effect=RuntimeError('db down')):
            with self.assertRaises(RuntimeError):
                Base_Impl().check_task_status(qid)


if __name__ == '__main__':
    unittest.main()
