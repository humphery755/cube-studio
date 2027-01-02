"""R6 配额管理对象与分配/查看界面（L36-1 残留）。

优先级：用户配额行（同项目+用户）> 项目组配额行 > 项目组 expand.max_parallel_resources > config 全局默认。
单任务上限：配额行 max_task_* 显式配置时拒绝超限；无配额行沿用既有 core.check_resource_* 自动收敛（不拒绝）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_quota_management.py'
"""
import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_quota import Quota
from myapp.models.model_team import Project
from myapp.utils import resource_quota
from myapp.utils.resource_quota import (
    check_parallel_quota,
    enforce_task_limits,
    get_quota_limits,
    get_task_limits,
)


class TestQuotaResolution(unittest.TestCase):

    NAME = 'r6-quota-proj-%d' % time.time()

    def setUp(self):
        from myapp.security import MyUser
        self.project = Project(
            name=self.NAME, describe='r6', type='org',
            expand='{"org": "public", "max_parallel_resources": {"cpu": 30}}')
        db.session.add(self.project)
        db.session.commit()
        self.user = db.session.query(MyUser).filter_by(username='admin').first()

    def tearDown(self):
        db.session.rollback()
        db.session.query(Quota).filter(Quota.project_id == self.project.id).delete()
        db.session.query(Project).filter_by(id=self.project.id).delete()
        db.session.commit()

    def _quota(self, **kw):
        kw.setdefault('name', 'q')
        kw.setdefault('project_id', self.project.id)
        q = Quota(**kw)
        db.session.add(q)
        db.session.commit()
        return q

    def test_no_quota_row_falls_back_to_expand_and_config(self):
        with mock.patch.dict(conf, {'MAX_PARALLEL_TASK_CPU': 100, 'MAX_PARALLEL_TASK_MEM': 500,
                                    'MAX_PARALLEL_TASK_GPU': 20}):
            self.assertEqual(get_quota_limits(self.project), {'cpu': 30, 'memory': 500, 'gpu': 20})

    def test_project_quota_row_overrides_expand(self):
        self._quota(max_parallel_cpu=10, max_parallel_mem=64, max_parallel_gpu=2)
        with mock.patch.dict(conf, {'MAX_PARALLEL_TASK_CPU': 100, 'MAX_PARALLEL_TASK_MEM': 500,
                                    'MAX_PARALLEL_TASK_GPU': 20}):
            self.assertEqual(get_quota_limits(self.project), {'cpu': 10, 'memory': 64, 'gpu': 2})

    def test_user_quota_row_overrides_project_row(self):
        self._quota(max_parallel_cpu=10, max_parallel_mem=64, max_parallel_gpu=2)
        self._quota(user_id=self.user.id, max_parallel_cpu=4, max_parallel_mem=8, max_parallel_gpu=1)
        self.assertEqual(get_quota_limits(self.project, user=self.user),
                         {'cpu': 4, 'memory': 8, 'gpu': 1})
        self.assertEqual(get_quota_limits(self.project, user=self.user.username),
                         {'cpu': 4, 'memory': 8, 'gpu': 1})

    def test_task_limits_from_row_or_config(self):
        with mock.patch.dict(conf, {'MAX_TASK_CPU': 50, 'MAX_TASK_MEM': 100, 'MAX_TASK_GPU': 8}):
            self.assertEqual(get_task_limits(self.project), {'cpu': 50, 'memory': 100, 'gpu': 8})
        self._quota(max_task_cpu=8, max_task_mem=16, max_task_gpu=2)
        self.assertEqual(get_task_limits(self.project), {'cpu': 8, 'memory': 16, 'gpu': 2})

    def test_enforce_task_limits_rejects_over_limit(self):
        self._quota(max_task_cpu=8, max_task_mem=16, max_task_gpu=2)
        enforce_task_limits(self.project, self.user, '8', '16G', '2')
        with self.assertRaises(MyappException):
            enforce_task_limits(self.project, self.user, '9', '16G', '2')
        with self.assertRaises(MyappException):
            enforce_task_limits(self.project, self.user, '2', '17G', '2')
        with self.assertRaises(MyappException):
            enforce_task_limits(self.project, self.user, '2', '16G', '3')

    def test_enforce_task_limits_noop_without_quota_row(self):
        with mock.patch.dict(conf, {'MAX_TASK_CPU': 8, 'MAX_TASK_MEM': 16, 'MAX_TASK_GPU': 2}):
            enforce_task_limits(self.project, self.user, '64', '128G', '8')

    def test_check_parallel_quota_uses_user_quota_row(self):
        self._quota(user_id=self.user.id, max_parallel_cpu=4, max_parallel_mem=8, max_parallel_gpu=1)
        with mock.patch.object(resource_quota, 'sum_running_resources',
                               return_value={'cpu': 3.0, 'memory': 6.0, 'gpu': 0.0}):
            with self.assertRaises(MyappException):
                check_parallel_quota(username=self.user.username, org='public', resource_cpu='2',
                                     resource_memory='4G', resource_gpu='0', project=self.project)


class TestQuotaValidation(unittest.TestCase):

    NAME = 'r6-quota-val-%d' % time.time()

    def setUp(self):
        from myapp.security import MyUser
        self.project = Project(name=self.NAME, describe='r6 val', type='org', expand='{"org": "public"}')
        db.session.add(self.project)
        db.session.commit()
        self.user = db.session.query(MyUser).filter_by(username='admin').first()

    def tearDown(self):
        db.session.rollback()
        db.session.query(Quota).filter(Quota.project_id == self.project.id).delete()
        db.session.query(Project).filter_by(id=self.project.id).delete()
        db.session.commit()

    def test_requires_project_or_user(self):
        from myapp.views.view_quota import validate_quota
        item = Quota(name='empty', project_id=None, user_id=None)
        with self.assertRaises(MyappException):
            validate_quota(item)

    def test_rejects_negative_limits(self):
        from myapp.views.view_quota import validate_quota
        item = Quota(name='neg', project_id=self.project.id, max_parallel_cpu=-1)
        with self.assertRaises(MyappException):
            validate_quota(item)

    def test_rejects_duplicate_scope(self):
        from myapp.views.view_quota import validate_quota
        db.session.add(Quota(name='first', project_id=self.project.id, max_parallel_cpu=1))
        db.session.commit()
        item = Quota(name='second', project_id=self.project.id, max_parallel_cpu=2)
        with self.assertRaises(MyappException):
            validate_quota(item)
        validate_quota(item, exclude_id=db.session.query(Quota).filter_by(project_id=self.project.id).first().id)

    def test_relationship_object_passes_scope_check(self):
        # REST 提交经 schema load 后只有 relationship 对象（外键列未回填），不应误判为缺少项目组/用户
        from myapp.views.view_quota import validate_quota
        item = Quota(name='rel', project=self.project, max_parallel_cpu=1)
        self.assertIsNone(item.project_id)
        validate_quota(item)

    def test_relationship_duplicate_scope_rejected(self):
        from myapp.views.view_quota import validate_quota
        db.session.add(Quota(name='first', project_id=self.project.id, max_parallel_cpu=1))
        db.session.commit()
        item = Quota(name='second', project=self.project, max_parallel_cpu=2)
        self.assertIsNone(item.project_id)
        with self.assertRaises(MyappException):
            validate_quota(item)

    def test_quota_usage_reports_running_usage(self):
        from myapp.views.view_quota import quota_usage
        quota = Quota(name='usage', project_id=self.project.id, max_parallel_cpu=10)
        db.session.add(quota)
        db.session.commit()
        with mock.patch.object(resource_quota, 'sum_running_resources',
                               return_value={'cpu': 2.0, 'memory': 4.0, 'gpu': 1.0}) as mocked:
            result = quota_usage(quota)
        self.assertEqual(result['usage'], {'cpu': 2.0, 'memory': 4.0, 'gpu': 1.0})
        self.assertEqual(result['limits']['cpu'], 10)
        mocked.assert_called_once()

    def test_quota_usage_propagates_k8s_failure(self):
        from myapp.views.view_quota import quota_usage
        quota = Quota(name='usage-fail', project_id=self.project.id, max_parallel_cpu=10)
        db.session.add(quota)
        db.session.commit()
        with mock.patch.object(resource_quota, 'sum_running_resources', side_effect=ConnectionError('k8s down')):
            with self.assertRaises(ConnectionError):
                quota_usage(quota)


if __name__ == '__main__':
    unittest.main()
