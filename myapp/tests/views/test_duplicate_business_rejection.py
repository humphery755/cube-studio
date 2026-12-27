"""BUG-005 业务拒绝回归：同名同版本数据集/模型重复提交，后端应返回 HTTP 4xx + 明确 message，
而非未处理 500（前端据此提示用户，表单不滞留）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_duplicate_business_rejection.py'
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder, db
from myapp.models.model_dataset import Dataset
from myapp.models.model_train_model import Training_Model


def _user(name='admin', admin=True):
    u = SimpleNamespace(username=name, id=1, is_admin=lambda: admin)
    u.get_id = lambda: u.id
    return u


def _purge_leftovers():
    # 清理历史运行残留（含早期命名 dup_ds/dup_model），保证用例自包含
    with app.app_context():
        db.session.rollback()
        for m in (Dataset, Training_Model):
            for r in db.session.query(m).filter(m.name.like('dup_%')).all():
                db.session.delete(r)
        db.session.commit()


_purge_leftovers()


def _api(kind):
    if kind == 'dataset':
        cls = 'Dataset_ModelView_Api'
    else:
        cls = 'Training_Model_ModelView_Api'
    for v in appbuilder.baseviews:
        if v.__class__.__name__ == cls:
            return v
    raise RuntimeError('%s 未注册' % cls)


def _post(view, body, user):
    with app.test_request_context(method='POST', json=body):
        from flask import g
        g.user = user
        return view.post()


def _put(view, pk, body, user):
    with app.test_request_context(method='PUT', json=body):
        from flask import g
        g.user = user
        return view.put(pk)


class DatasetDuplicateRejectionTest(unittest.TestCase):
    def setUp(self):
        self.created_ids = []

    def tearDown(self):
        db.session.rollback()
        for rid in self.created_ids:
            db.session.query(Dataset).filter(Dataset.id == rid).delete()
        db.session.commit()

    def _seed(self, name, version='latest'):
        row = Dataset(name=name, version=version, label='t', describe='t',
                      owner='admin,*', features='{}')
        db.session.add(row)
        db.session.commit()
        self.created_ids.append(row.id)
        return row.id

    def test_duplicate_returns_422_with_message(self):
        self._seed('dup_ds_a')
        resp = _post(_api('dataset'), {'name': 'dup_ds_a', 'version': 'latest'}, _user())
        self.assertIn(resp.status_code, (400, 422), resp.status_code)
        payload = resp.get_json(silent=True) or {}
        self.assertIn('同名同版本数据集已存在', str(payload.get('message')))
        self.assertEqual(payload.get('status'), 1)

    def test_different_version_allowed_to_pass_dup_check(self):
        self._seed('dup_ds_b')
        resp = _post(_api('dataset'), {'name': 'dup_ds_b', 'version': 'v2'}, _user())
        # 未命中重复校验（v2 不同于 latest）：不应出现重复登记拒绝文案
        body = resp.get_data(as_text=True)
        self.assertNotIn('同名同版本数据集已存在', body)

    def test_edit_same_row_keeps_dup_check_excluding_self(self):
        rid = self._seed('dup_ds_c')
        # 编辑自身 name/version 不变：允许通过（排除自身 id）
        db.session.rollback()
        resp = _put(_api('dataset'), rid, {'name': 'dup_ds_c', 'version': 'latest'}, _user())
        self.assertNotIn('同名同版本数据集已存在', resp.get_data(as_text=True))


class ModelDuplicateRejectionTest(unittest.TestCase):
    def setUp(self):
        self.created_ids = []

    def tearDown(self):
        db.session.rollback()
        for rid in self.created_ids:
            db.session.query(Training_Model).filter(Training_Model.id == rid).delete()
        db.session.commit()

    def _seed(self, name, version='v1'):
        row = Training_Model(name=name, version=version, describe='t', path='/mnt/a',
                             download_url='', run_id='r_' + name, run_time='2026-01-01',
                             framework='sklearn', metrics='{}', api_type='serving',
                             project_id=1, created_by_fk=1, changed_by_fk=1)
        db.session.add(row)
        db.session.commit()
        self.created_ids.append(row.id)
        return row.id

    def test_duplicate_returns_422_with_message(self):
        self._seed('dup_model_a')
        resp = _post(_api('model'), {'name': 'dup_model_a', 'version': 'v1'}, _user())
        self.assertIn(resp.status_code, (400, 422), resp.status_code)
        payload = resp.get_json(silent=True) or {}
        self.assertIn('同名同版本模型已存在', str(payload.get('message')))


if __name__ == '__main__':
    unittest.main()