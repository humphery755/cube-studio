"""D1 save_dataset 端点测试：权限/状态/文件三重校验与 dataset 登记。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_sqllab_save_dataset.py'
"""
import datetime
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.models.model_dataset import Dataset
from myapp.views.view_sqllab import Sqllab_Query_View

RESULT_DIR = '/data/k8s/kubeflow/global/sqllab/result'


def _user(name, admin=False):
    return SimpleNamespace(username=name, id=1, is_admin=lambda: admin)


class SaveDatasetTest(unittest.TestCase):
    def setUp(self):
        self.qid = None
        self.dataset_ids = []

    def tearDown(self):
        db.session.rollback()
        if self.qid:
            db.session.query(Sqllab_Query).filter(Sqllab_Query.id == self.qid).delete()
        for did in self.dataset_ids:
            db.session.query(Dataset).filter(Dataset.id == did).delete()
        db.session.commit()
        path = os.path.join(RESULT_DIR, '%s.csv' % self.qid) if self.qid else None
        if path and os.path.exists(path):
            os.remove(path)

    def _create_query(self, status='success', qsql='select 1 as a limit 1'):
        q = Sqllab_Query(
            submit_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            engine_arg1='mysql', engine_arg2='', qsql=qsql,
            username='admin', status=status, expand='{}')
        db.session.add(q)
        db.session.commit()
        self.qid = q.id
        return q.id

    def _write_result(self, qid):
        os.makedirs(RESULT_DIR, exist_ok=True)
        with open(os.path.join(RESULT_DIR, '%s.csv' % qid), 'w', encoding='utf-8-sig') as f:
            f.write('a,b\n1,x\n2,y\n')

    def _save(self, qid, user, body=None):
        with app.test_request_context(method='POST', json=body or {}):
            from flask import g
            g.user = user
            return Sqllab_Query_View().save_dataset(qid)

    def test_success_task_registers_dataset(self):
        qid = self._create_query()
        self._write_result(qid)
        res = self._save(qid, _user('admin', admin=True))
        self.assertEqual(res['err_msg'], '')
        self.dataset_ids.append(res['dataset_id'])
        row = db.session.query(Dataset).filter_by(id=res['dataset_id']).first()
        db.session.rollback()
        self.assertEqual(row.path, '/data/k8s/kubeflow/global/sqllab/result/%s.csv' % qid)
        self.assertEqual(row.name, 'sqllab_%s' % qid)
        self.assertIn('select 1', row.describe)
        self.assertEqual(row.source_type, 'sqllab')
        self.assertEqual(row.owner, 'admin,*')

    def test_non_success_task_rejected(self):
        qid = self._create_query(status='failure')
        res = self._save(qid, _user('admin', admin=True))
        self.assertIn('仅查询成功', res['err_msg'])

    def test_missing_result_file_rejected(self):
        qid = self._create_query()
        res = self._save(qid, _user('admin', admin=True))
        self.assertIn('结果文件不存在', res['err_msg'])

    def test_duplicate_name_rejected(self):
        qid = self._create_query()
        self._write_result(qid)
        res1 = self._save(qid, _user('admin', admin=True))
        self.dataset_ids.append(res1['dataset_id'])
        res2 = self._save(qid, _user('admin', admin=True))
        self.assertIn('已存在', res2['err_msg'])

    def test_stranger_rejected(self):
        qid = self._create_query()
        res = self._save(qid, _user('stranger'))
        self.assertEqual(res['err_msg'], 'no permission')

    def test_missing_query_raises(self):
        with app.test_request_context(method='POST', json={}):
            from flask import g
            g.user = _user('admin', admin=True)
            with self.assertRaises(RuntimeError):
                Sqllab_Query_View().save_dataset(999999)


if __name__ == '__main__':
    unittest.main()
