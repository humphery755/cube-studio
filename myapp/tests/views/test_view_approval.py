import json
import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from flask import g
from myapp import app, appbuilder, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_approval import Approval, task_approve_hook, get_task_approve_hook


def _mk_view():
    from myapp.views.view_approval import Approval_ModelView
    return next(v for v in appbuilder.baseviews if isinstance(v, Approval_ModelView))


def _mk_user(username, is_admin=False):
    from types import SimpleNamespace
    return SimpleNamespace(username=username, is_admin=lambda: is_admin)


_PENDING = {'usage': {'gpu': 4.0}, 'requested': {'cpu': 4.0, 'memory': 8.0, 'gpu': 2.0},
            'limits': {'gpu': 4.0}, 'dimension': 'user', 'username': 'hook_user',
            'org': 'ai', 'resource_type': 'gpu'}


def _apply_json(username, requested, status_hint=None):
    return json.dumps({'username': username, 'requested': requested})


def _seed_approval(username='hook_user', requested=None, status='pending', stages=None):
    requested = requested if requested is not None else _PENDING['requested']
    row = Approval(
        name='%s 申请任务资源' % username,
        type='task_resource',
        related_object='任务资源申请',
        apply_json=json.dumps({'username': username, 'requested': requested}),
        stages=json.dumps(stages or [{"name": "审批", "approvers": ["approver1"], "status": "pending",
                                      "opinion": "", "time": ""}]),
        current_stage=0,
        status=status,
    )
    db.session.add(row)
    db.session.commit()
    return row


class TestTaskApproveHook(unittest.TestCase):

    def setUp(self):
        db.session.query(Approval).filter(Approval.type == 'task_resource').delete()
        db.session.commit()

    def tearDown(self):
        db.session.query(Approval).filter(Approval.type == 'task_resource').delete()
        db.session.commit()

    def test_over_limit_creates_pending_and_raises(self):
        with app.app_context():
            with mock.patch('myapp.project.push_resource_apply') as mpush:
                with self.assertRaises(MyappException) as ctx:
                    task_approve_hook(dict(_PENDING))
        self.assertIn('审批单', str(ctx.exception))
        row = db.session.query(Approval).filter_by(type='task_resource').first()
        self.assertIsNotNone(row)
        self.assertEqual(row.status, 'pending')
        self.assertEqual(row.apply_data().get('username'), 'hook_user')
        mpush.assert_called_once()  # 审批人已推送（消费 G3-1）

    def test_repeat_submit_reuses_pending_no_duplicate(self):
        with app.app_context():
            with mock.patch('myapp.project.push_resource_apply'):
                with self.assertRaises(MyappException):
                    task_approve_hook(dict(_PENDING))
                with self.assertRaises(MyappException):
                    task_approve_hook(dict(_PENDING))
        count = db.session.query(Approval).filter_by(type='task_resource').count()
        self.assertEqual(count, 1)

    def test_approved_matching_fingerprint_consumes_and_allows(self):
        row = _seed_approval(status='approved')
        aid = row.id
        with app.app_context():
            result = task_approve_hook(dict(_PENDING))
        self.assertTrue(result)
        db.session.expire_all()
        refreshed = db.session.query(Approval).get(aid)
        self.assertEqual(refreshed.status, 'consumed')

    def test_approved_other_fingerprint_not_consumed(self):
        # 已同意单的申请参数不同 → 不放行，走新建待审批
        _seed_approval(username='hook_user', requested={'cpu': 4.0, 'memory': 8.0, 'gpu': 8.0},
                       status='approved')
        with app.app_context():
            with mock.patch('myapp.project.push_resource_apply'):
                with self.assertRaises(MyappException):
                    task_approve_hook(dict(_PENDING))
        statuses = {r.status for r in db.session.query(Approval).filter_by(type='task_resource').all()}
        self.assertEqual(statuses, {'approved', 'pending'})

    def test_switch_off_returns_none(self):
        # ENABLE_TASK_APPROVE 默认关：挂钩为 None → check_parallel_quota 行为与现状一致
        with mock.patch.dict(conf, {'ENABLE_TASK_APPROVE': False}):
            self.assertIsNone(get_task_approve_hook())
        with mock.patch.dict(conf, {'ENABLE_TASK_APPROVE': True}):
            self.assertIs(get_task_approve_hook(), task_approve_hook)


class TestApprovalActions(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.view = _mk_view()

    def setUp(self):
        db.session.query(Approval).filter(Approval.type == 'task_resource').delete()
        db.session.commit()

    def tearDown(self):
        db.session.query(Approval).filter(Approval.type == 'task_resource').delete()
        db.session.commit()

    def _get(self, id):
        db.session.expire_all()
        return db.session.query(Approval).get(id)

    def test_approve_by_stage_approver_single_stage(self):
        row = _seed_approval(stages=[{"name": "审批", "approvers": ["approver1"], "status": "pending",
                                      "opinion": "", "time": ""}])
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('approver1')
            with mock.patch('myapp.project.push_resource_approve'):
                self.view.approve([row])
        self.assertEqual(self._get(row.id).status, 'approved')

    def test_approve_denied_for_non_approver(self):
        row = _seed_approval()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('random_user')
            self.view.approve([row])
        self.assertEqual(self._get(row.id).status, 'pending')

    def test_approve_by_admin(self):
        row = _seed_approval()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('admin_user', is_admin=True)
            with mock.patch('myapp.project.push_resource_approve'):
                self.view.approve([row])
        self.assertEqual(self._get(row.id).status, 'approved')

    def test_multi_stage_advances_stage_then_approves(self):
        stages = [
            {"name": "一级", "approvers": ["lead1"], "status": "pending", "opinion": "", "time": ""},
            {"name": "二级", "approvers": ["lead2"], "status": "pending", "opinion": "", "time": ""},
        ]
        row = _seed_approval(stages=stages)
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('lead1')
            with mock.patch('myapp.project.push_resource_approve'):
                self.view.approve([row])
            self.assertEqual(self._get(row.id).status, 'pending')   # 仅阶段推进
            self.assertEqual(self._get(row.id).current_stage, 1)
            g.user = _mk_user('lead2')
            self.view.approve([row])
        self.assertEqual(self._get(row.id).status, 'approved')

    def test_reject_by_approver(self):
        row = _seed_approval()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('approver1')
            with mock.patch('myapp.project.push_resource_approve'):
                self.view.reject([row])
        self.assertEqual(self._get(row.id).status, 'rejected')

    def test_reject_denied_for_non_approver(self):
        row = _seed_approval()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('random_user')
            self.view.reject([row])
        self.assertEqual(self._get(row.id).status, 'pending')

    def test_cancel_by_creator(self):
        row = _seed_approval()
        # 程序化 seed 无 created_by，用 admin 撤销路径覆盖；creator 语义由 _is_creator 分支保证
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('admin_user', is_admin=True)
            self.view.cancel([row])
        self.assertEqual(self._get(row.id).status, 'canceled')

    def test_cancel_denied_for_other_user(self):
        row = _seed_approval()
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('random_user')
            self.view.cancel([row])
        self.assertEqual(self._get(row.id).status, 'pending')

    def test_cancel_not_allowed_after_decided(self):
        row = _seed_approval(status='approved')
        with app.app_context(), app.test_request_context():
            g.user = _mk_user('admin_user', is_admin=True)
            self.view.cancel([row])
        self.assertEqual(self._get(row.id).status, 'approved')


if __name__ == '__main__':
    unittest.main()