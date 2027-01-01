"""WP-B1 6 场景配额：单任务上限 + 并行总和（resource_quota）+ 历史任务总和（OpenCost 本自然月资源小时）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_billing_quota_scenes.py'
"""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from sqlalchemy import inspect, text

from myapp import conf, db
from myapp.exceptions import MyappException
from myapp.models.model_quota import Quota
from myapp.models.model_team import Project
from myapp.security import MyUser
from myapp.utils import resource_quota
from myapp.utils.billing import quota_scenes

STAMP = int(time.time())
USERNAME = 'billing-quota-%d' % STAMP
PROJECT_NAME = 'billing-quota-proj-%d' % STAMP


def ensure_quota_history_columns():
    """dev 库 quota 表补历史总和列（迁移 b1c2d3e4f5a6 未执行时由测试自备 schema，幂等）。"""
    existing = {c['name'] for c in inspect(db.engine).get_columns('quota')}
    for name in ('max_history_cpu', 'max_history_mem', 'max_history_gpu'):
        if name not in existing:
            db.session.execute(text('ALTER TABLE quota ADD COLUMN %s INTEGER NOT NULL DEFAULT 0' % name))
    db.session.commit()


def _cleanup_user(username):
    user = db.session.query(MyUser).filter_by(username=username).first()
    if user is not None:
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
        db.session.query(MyUser).filter(MyUser.id == user.id).delete()
        db.session.commit()
    return user


class QuotaSceneBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        ensure_quota_history_columns()
        _cleanup_user(USERNAME)
        db.session.query(Project).filter_by(name=PROJECT_NAME).delete()
        db.session.commit()
        cls.user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                          first_name=USERNAME, last_name=USERNAME, balance='{}')
        db.session.add(cls.user)
        cls.project = Project(name=PROJECT_NAME, describe='quota scenes', type='org',
                              expand='{"org": "public"}')
        db.session.add(cls.project)
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        db.session.rollback()
        db.session.query(Quota).filter(Quota.project_id == cls.project.id).delete()
        db.session.query(Quota).filter(Quota.user_id == cls.user.id).delete()
        db.session.query(Project).filter(Project.id == cls.project.id).delete()
        db.session.commit()
        _cleanup_user(USERNAME)

    def setUp(self):
        db.session.rollback()
        db.session.query(Quota).filter(Quota.project_id == self.project.id).delete()
        db.session.query(Quota).filter(Quota.user_id == self.user.id).delete()
        db.session.commit()

    def _quota(self, **kw):
        kw.setdefault('name', 'q')
        kw.setdefault('project_id', self.project.id)
        row = Quota(**kw)
        db.session.add(row)
        db.session.commit()
        return row


class HistoryLimitsTest(QuotaSceneBase):

    def test_config_default(self):
        with mock.patch.dict(conf, {'MAX_HISTORY_TASK_CPU': 100, 'MAX_HISTORY_TASK_MEM': 200,
                                    'MAX_HISTORY_TASK_GPU': 3}):
            self.assertEqual(resource_quota.get_history_limits(self.project),
                             {'cpu': 100, 'memory': 200, 'gpu': 3})

    def test_project_row_overrides_config(self):
        self._quota(max_history_cpu=10, max_history_mem=20, max_history_gpu=1)
        with mock.patch.dict(conf, {'MAX_HISTORY_TASK_CPU': 100, 'MAX_HISTORY_TASK_MEM': 200,
                                    'MAX_HISTORY_TASK_GPU': 3}):
            self.assertEqual(resource_quota.get_history_limits(self.project, user=self.user),
                             {'cpu': 10, 'memory': 20, 'gpu': 1})

    def test_user_row_overrides_project_row(self):
        self._quota(max_history_cpu=10, max_history_mem=20, max_history_gpu=1)
        self._quota(user_id=self.user.id, project_id=self.project.id,
                    max_history_cpu=2, max_history_mem=4, max_history_gpu=1)
        self.assertEqual(resource_quota.get_history_limits(self.project, user=self.user),
                         {'cpu': 2, 'memory': 4, 'gpu': 1})

    def test_user_level_row_without_project(self):
        self._quota(user_id=self.user.id, project_id=None,
                    max_history_cpu=2, max_history_mem=4, max_history_gpu=1)
        self.assertEqual(resource_quota.get_history_limits(None, user=self.user),
                         {'cpu': 2, 'memory': 4, 'gpu': 1})


class CheckSceneQuotaTest(QuotaSceneBase):

    ZERO_CONF = {
        'MAX_PARALLEL_TASK_CPU': 0, 'MAX_PARALLEL_TASK_MEM': 0, 'MAX_PARALLEL_TASK_GPU': 0,
        'MAX_TASK_CPU': 0, 'MAX_TASK_MEM': 0, 'MAX_TASK_GPU': 0,
        'MAX_HISTORY_TASK_CPU': 0, 'MAX_HISTORY_TASK_MEM': 0, 'MAX_HISTORY_TASK_GPU': 0,
    }

    def test_all_six_scenes_accepted(self):
        with mock.patch.dict(conf, self.ZERO_CONF):
            for scene in quota_scenes.SCENES:
                quota_scenes.check_scene_quota(scene, self.user, self.project, '1', '1G', '0')

    def test_unknown_scene_rejected(self):
        with self.assertRaises(MyappException):
            quota_scenes.check_scene_quota('training', self.user, self.project, '1', '1G', '0')

    def test_no_quota_row_passes_without_k8s_or_opencost(self):
        with mock.patch.dict(conf, self.ZERO_CONF), \
             mock.patch.object(resource_quota, 'K8s') as k8s_cls, \
             mock.patch('myapp.utils.billing.metering.month_usage') as month_usage:
            quota_scenes.check_scene_quota('notebook', self.user, self.project, '4', '8G', '1')
        k8s_cls.assert_not_called()
        month_usage.assert_not_called()

    def test_single_task_limit_enforced(self):
        self._quota(max_task_gpu=1)
        with self.assertRaises(MyappException) as ctx:
            quota_scenes.check_scene_quota('pipeline', self.user, self.project, '1', '1G', '2')
        self.assertIn('单任务', str(ctx.exception))

    def test_parallel_limit_enforced(self):
        self._quota(max_parallel_cpu=4)
        with mock.patch.dict(conf, {'PARALLEL_TASK_QUOTA_BY': 'user'}), \
             mock.patch.object(resource_quota, 'sum_running_resources',
                               return_value={'cpu': 3.0, 'memory': 1.0, 'gpu': 0.0}):
            with self.assertRaises(MyappException) as ctx:
                quota_scenes.check_scene_quota('inference', self.user, self.project, '2', '1G', '0')
        self.assertIn('并行', str(ctx.exception))

    def test_parallel_check_k8s_failure_propagates(self):
        self._quota(max_parallel_cpu=4)
        with mock.patch.object(resource_quota, 'sum_running_resources',
                               side_effect=ConnectionError('k8s down')):
            with self.assertRaises(ConnectionError):
                quota_scenes.check_scene_quota('service', self.user, self.project, '2', '1G', '0')

    def test_history_limit_rejected(self):
        self._quota(max_history_gpu=1)
        with mock.patch.dict(conf, self.ZERO_CONF), \
             mock.patch('myapp.utils.billing.metering.month_usage',
                        return_value={'cpu': 0.0, 'memory': 0.0, 'gpu': 5.0}) as month_usage:
            with self.assertRaises(MyappException) as ctx:
                quota_scenes.check_scene_quota('service', self.user, self.project, '0', '0G', '0')
        self.assertIn('历史', str(ctx.exception))
        self.assertIn('gpu', str(ctx.exception))
        month_usage.assert_called_once_with(username=self.user.username, project=None)

    def test_history_limit_allows_under_limit(self):
        self._quota(max_history_gpu=10)
        with mock.patch.dict(conf, self.ZERO_CONF), \
             mock.patch('myapp.utils.billing.metering.month_usage',
                        return_value={'cpu': 0.0, 'memory': 0.0, 'gpu': 2.0}):
            quota_scenes.check_scene_quota('docker', self.user, self.project, '0', '0G', '0')

    def test_history_uses_project_when_no_user(self):
        self._quota(max_history_cpu=1)
        with mock.patch.dict(conf, self.ZERO_CONF), \
             mock.patch('myapp.utils.billing.metering.month_usage',
                        return_value={'cpu': 3.0, 'memory': 0.0, 'gpu': 0.0}) as month_usage:
            with self.assertRaises(MyappException):
                quota_scenes.check_scene_quota('nni', None, self.project, '0', '0G', '0')
        month_usage.assert_called_once_with(username=None, project=self.project.name)

    def test_history_check_propagates_opencost_failure(self):
        self._quota(max_history_gpu=10)
        with mock.patch.dict(conf, self.ZERO_CONF), \
             mock.patch('myapp.utils.billing.metering.month_usage',
                        side_effect=MyappException('OpenCost 不可达')):
            with self.assertRaises(MyappException):
                quota_scenes.check_scene_quota('notebook', self.user, self.project, '0', '0G', '0')


if __name__ == '__main__':
    unittest.main()
