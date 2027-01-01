"""WP-B1 定时任务 task.day_bill：每天 03:10 生成昨日日结账单（OpenCost 数据源，幂等）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/tasks/test_day_bill.py'
"""
import datetime
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import db
from myapp.models.model_bill import Bill
from myapp.security import MyUser
from myapp.tasks import billing as billing_task
from myapp.tasks.celery_app import celery_app

STAMP = int(time.time())
USERNAME = 'billing-daytask-%d' % STAMP


def _cleanup_user(username):
    user = db.session.query(MyUser).filter_by(username=username).first()
    if user is not None:
        db.session.query(Bill).filter(Bill.user_id == user.id).delete(synchronize_session=False)
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
        db.session.query(MyUser).filter(MyUser.id == user.id).delete()
        db.session.commit()
    return user


class DayBillTaskTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Bill.__table__])
        _cleanup_user(USERNAME)
        user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                      first_name=USERNAME, last_name=USERNAME, balance='{}')
        db.session.add(user)
        db.session.commit()
        cls.user = user

    @classmethod
    def tearDownClass(cls):
        db.session.rollback()
        _cleanup_user(USERNAME)

    def setUp(self):
        db.session.rollback()
        db.session.query(Bill).filter(Bill.user_id == self.user.id).delete(synchronize_session=False)
        db.session.commit()

    def _day_rows(self, date_str):
        return [{
            'pod': 'task-pod-1', 'namespace': 'pipeline', 'minutes': 120,
            'cpu_core_hours': 4.0, 'ram_gb_hours': 8.0, 'gpu_hours': 2.0,
            'cpu_cost': 0.3, 'ram_cost': 0.28, 'gpu_cost': 32.0, 'total_cost': 32.58,
            'user': USERNAME, 'project': 'team-a', 'pod_type': 'task', 'labels': {},
        }]

    def test_task_registered(self):
        self.assertIn('task.day_bill', celery_app.tasks)

    def test_generates_yesterday_bill_idempotently(self):
        yesterday = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        with mock.patch('myapp.utils.billing.metering.day_usage',
                        side_effect=lambda date_str: self._day_rows(date_str)) as day_usage:
            result = billing_task.day_bill.run()
        self.assertEqual(result['date'], yesterday)
        self.assertEqual(result['bill_count'], 1)
        day_usage.assert_called_once_with(yesterday)
        # 任务用独立 session（session_scope nullpool）提交，主 session 先 rollback 再读（避免快照旧值）
        db.session.rollback()
        bills = db.session.query(Bill).filter(Bill.user_id == self.user.id, Bill.date == yesterday).all()
        self.assertEqual(len(bills), 1)
        self.assertEqual(float(bills[0].amount), 32.58)
        self.assertEqual(bills[0].bill_id, 'DB%s-%s' % (yesterday.replace('-', ''), self.user.id))
        self.assertEqual(bills[0].expand_dict['bill_type'], 'day_bill')
        # 重复调度同日期幂等
        with mock.patch('myapp.utils.billing.metering.day_usage',
                        side_effect=lambda date_str: self._day_rows(date_str)):
            billing_task.day_bill.run()
        db.session.rollback()
        count = db.session.query(Bill).filter(Bill.user_id == self.user.id, Bill.date == yesterday).count()
        self.assertEqual(count, 1)

    def test_opencost_failure_propagates(self):
        with mock.patch('myapp.utils.billing.metering.day_usage',
                        side_effect=RuntimeError('OpenCost 不可达')):
            with self.assertRaises(RuntimeError):
                billing_task.day_bill.run()


if __name__ == '__main__':
    unittest.main()
