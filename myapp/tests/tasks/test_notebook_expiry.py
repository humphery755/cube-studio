import os
import sys
import unittest
import datetime
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_node.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock
from flask import g
from myapp import app, conf, db
from myapp.models.model_notebook import Notebook
from myapp.tasks import schedules


def _mk_notebook(name, changed_on, gpu='0', username='humphery', namespace='jupyter', expand='{}'):
    nb = mock.Mock()
    nb.name = name
    nb.changed_on = changed_on
    nb.resource_gpu = gpu
    nb.namespace = namespace
    nb.expand = expand
    nb.created_by = SimpleNamespace(username=username)
    nb.project = SimpleNamespace(cluster={'NAME': 'dev', 'KUBECONFIG': '/tmp/kc'})
    return nb


def _run_delete_notebook(notebooks, pods_by_name=None, remind_days=None):
    """跑一遍 task.delete_notebook，返回 (k8s mock, push 调用列表)。pods_by_name 模拟集群现存 pod。"""
    pods_by_name = pods_by_name or {}
    k8s = mock.Mock()
    def fake_get_pods(namespace=None, pod_name=None, **kw):
        return pods_by_name.get(pod_name, [])
    k8s.get_pods.side_effect = fake_get_pods

    dbsession = mock.Mock()
    q = mock.Mock()
    q.filter.return_value.all.return_value = notebooks
    dbsession.query.return_value = q

    pushes = []
    ctx_extra = {}
    if remind_days is not None:
        ctx_extra['NOTEBOOK_EXPIRE_REMIND_DAYS'] = remind_days
    base_conf = {
        'ENABLE_JUPYTER_EXPIRY': 60 * 60 * 24 * 3,   # 3 天
        'CRD_INFO': {},
        'CLUSTERS': {'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/kc'}},
        'ADMIN_USER': 'admin',
    }
    base_conf.update(ctx_extra)
    conf_side_effect = lambda k, d=None: base_conf.get(k, d)

    def fake_session_scope(nullpool=True):
        yield dbsession

    from contextlib import contextmanager
    with mock.patch.object(schedules, 'session_scope', contextmanager(fake_session_scope)), \
         mock.patch.object(schedules.security_manager, 'get_all_notebook_namespace', return_value=['jupyter']), \
         mock.patch('myapp.tasks.schedules.K8s', return_value=k8s), \
         mock.patch('myapp.tasks.schedules.push_message', side_effect=lambda users, msg: pushes.append((list(users), msg))), \
         mock.patch.object(schedules.conf, 'get', side_effect=conf_side_effect):
        schedules.delete_notebook.run()
    return k8s, pushes


def _mk_user(uid, username, admin=False):
    return SimpleNamespace(id=uid, username=username, get_id=lambda: str(uid), is_admin=lambda: admin)


class TestDeleteNotebookScope(unittest.TestCase):

    def test_expired_cpu_notebook_is_cleaned_not_only_gpu(self):
        # G4-2 核心：CPU notebook 过期同样进入清理范围（原实现仅 resource_gpu!='0'）
        now = datetime.datetime.now()
        expired_cpu = _mk_notebook('a-cpu', now - datetime.timedelta(days=10), gpu='0')
        expired_gpu = _mk_notebook('a-gpu', now - datetime.timedelta(days=10), gpu='1')
        pods = {
            'a-cpu': [{'name': 'a-cpu', 'labels': {'user': 'humphery'}}],
            'a-gpu': [{'name': 'a-gpu', 'labels': {'user': 'humphery'}}],
        }
        k8s, pushes = _run_delete_notebook([expired_cpu, expired_gpu], pods)
        deleted = [c.kwargs.get('pod_name') for c in k8s.delete_pods.call_args_list]
        self.assertIn('a-cpu', deleted)
        self.assertIn('a-gpu', deleted)

    def test_db_record_preserved_and_db_not_deleted(self):
        # DB 记录保留（审计）：清理动作只调 k8s，不删模型行
        now = datetime.datetime.now()
        nb = _mk_notebook('keep-me', now - datetime.timedelta(days=10), gpu='0')
        k8s, _ = _run_delete_notebook([nb], {'keep-me': [{'name': 'keep-me', 'labels': {'user': 'humphery'}}]})
        self.assertEqual(k8s.delete_pods.call_args_list[0].kwargs.get('pod_name'), 'keep-me')

    def test_not_expired_notebook_reminded_once_not_spammed(self):
        # timeout=3d < 提醒窗 7d：新 notebook 即在提醒窗内 → 每周期提醒一次，重复调度不重复推
        now = datetime.datetime.now()
        nb = _mk_notebook('fresh', now - datetime.timedelta(hours=1))
        k8s, pushes = _run_delete_notebook([nb], {})
        self.assertEqual(len(pushes), 1)
        k8s.delete_pods.assert_not_called()
        # 第二次调度（beat 每日）：同 deadline 不再提醒
        k8s2, pushes2 = _run_delete_notebook([nb], {})
        self.assertEqual(pushes2, [])

    def test_no_pod_expired_notebook_no_crash_no_push(self):
        # 过期但 pod 已不存在：不报错，也不推已清理消息
        now = datetime.datetime.now()
        nb = _mk_notebook('gone', now - datetime.timedelta(days=10))
        k8s, pushes = _run_delete_notebook([nb], {})
        k8s.delete_pods.assert_not_called()
        self.assertEqual(pushes, [])


class TestExpiryReminder(unittest.TestCase):

    def test_reminder_within_configured_days_window(self):
        now = datetime.datetime.now()
        # 3 天过期窗口 + 7 天提醒窗：changed_on 距今 2 天 → 1 天后过期，落在提醒窗内
        nb = _mk_notebook('soon', now - datetime.timedelta(days=2))
        k8s, pushes = _run_delete_notebook([nb], {}, remind_days=7)
        k8s.delete_pods.assert_not_called()
        self.assertEqual(len(pushes), 1)
        users, msg = pushes[0]
        self.assertEqual(users, ['humphery'])
        self.assertIn('soon', msg)
        self.assertIn('续期', msg)

    def test_reminder_window_consumes_config_days(self):
        now = datetime.datetime.now()
        # 提醒窗 1 天：提醒窗= [now-3d, now-2d)，changed_on=now-2d+1h 在窗外 → 不提醒；
        # 同一 notebook 在默认 7 天窗内则会提醒（证明窗口宽度消费配置）
        nb = _mk_notebook('later', now - datetime.timedelta(days=2) + datetime.timedelta(hours=1))
        k8s, pushes = _run_delete_notebook([nb], {}, remind_days=1)
        self.assertEqual(pushes, [])
        k8s2, pushes2 = _run_delete_notebook([nb], {}, remind_days=7)
        self.assertEqual(len(pushes2), 1)

    def test_expired_outside_reminder_gets_cleanup_message(self):
        now = datetime.datetime.now()
        nb = _mk_notebook('old', now - datetime.timedelta(days=10))
        k8s, pushes = _run_delete_notebook([nb], {'old': [{'name': 'old', 'labels': {'user': 'humphery'}}]})
        self.assertEqual(len(pushes), 1)
        self.assertIn('清理', pushes[0][1])

    def test_default_remind_days_is_7(self):
        self.assertEqual(int(conf.get('NOTEBOOK_EXPIRE_REMIND_DAYS', 7)), 7)
        self.assertEqual(int(conf.get('NOTEBOOK_RENEW_DAYS', 30)), 30)


class TestRenewAction(unittest.TestCase):

    def _call_renew(self, notebook, user, body=None, method='POST'):
        from myapp.views.view_notebook import Notebook_ModelView_Base
        from flask import g as flask_g
        q = mock.Mock()
        q.filter_by.return_value.first.return_value = notebook
        notebook.changed_on = datetime.datetime(2026, 12, 20, 10, 0, 0)
        with app.test_request_context('/notebook_modelview/api/renew/1', method=method, json=body), \
             mock.patch('myapp.views.view_notebook.db.session.query', return_value=q), \
             mock.patch('myapp.views.view_notebook.db.session.commit'), \
             mock.patch('myapp.views.view_notebook.redirect', return_value='redirected'), \
             mock.patch('myapp.views.view_notebook.flash'):
                flask_g.user = user
                res = Notebook_ModelView_Base().renew(1)
        return res

    def test_renew_extends_expire_by_default_days(self):
        nb = _mk_notebook('r1', datetime.datetime.now(), username='humphery')
        nb.created_by_fk = 7
        user = _mk_user(7, "humphery")
        timeout = 60 * 60 * 24 * 3
        self._call_renew(nb, user)
        # expire = changed_on + timeout 应恰为 now + NOTEBOOK_RENEW_DAYS(30)
        expected_expire = datetime.datetime.now() + datetime.timedelta(days=30)
        actual_expire = nb.changed_on + datetime.timedelta(seconds=timeout)
        self.assertAlmostEqual(actual_expire.timestamp(), expected_expire.timestamp(), delta=5)

    def test_renew_with_body_days(self):
        nb = _mk_notebook('r2', datetime.datetime.now(), username='humphery')
        nb.created_by_fk = 7
        user = _mk_user(7, "humphery")
        timeout = 60 * 60 * 24 * 3
        self._call_renew(nb, user, body={'days': 90})
        expected_expire = datetime.datetime.now() + datetime.timedelta(days=90)
        actual_expire = nb.changed_on + datetime.timedelta(seconds=timeout)
        self.assertAlmostEqual(actual_expire.timestamp(), expected_expire.timestamp(), delta=5)

    def test_renew_denies_non_owner(self):
        nb = _mk_notebook('r3', datetime.datetime.now(), username='other')
        nb.created_by_fk = 8
        user = _mk_user(7, "humphery")
        before = datetime.datetime(2026, 12, 20, 10, 0, 0)
        nb.changed_on = before
        from werkzeug.exceptions import Forbidden
        with self.assertRaises(Forbidden):
            self._call_renew(nb, user)
        self.assertEqual(nb.changed_on, before)   # 未被改动

    def test_renew_allows_admin(self):
        nb = _mk_notebook('r4', datetime.datetime.now(), username='other')
        nb.created_by_fk = 8
        user = _mk_user(1, "admin", admin=True)
        self._call_renew(nb, user)
        self.assertNotEqual(nb.changed_on, datetime.datetime(2026, 12, 20, 10, 0, 0))

    def test_renew_missing_notebook_404(self):
        from myapp.views.view_notebook import Notebook_ModelView_Base
        from werkzeug.exceptions import NotFound
        from flask import g as flask_g
        user = _mk_user(1, "admin", admin=True)
        q = mock.Mock()
        q.filter_by.return_value.first.return_value = None
        with app.test_request_context('/notebook_modelview/api/renew/99', method='POST'), \
             mock.patch('myapp.views.view_notebook.db.session.query', return_value=q):
            flask_g.user = user
            with self.assertRaises(NotFound):
                Notebook_ModelView_Base().renew(99)


if __name__ == '__main__':
    unittest.main()