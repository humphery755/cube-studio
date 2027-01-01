"""WP-B1 日结账单与余额支付：OpenCost 行 → 本地日结账单（同 user+date 幂等）、余额支付幂等（含 Lago 镜像）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_billing_day_bill.py'
"""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.security import MyUser
from myapp.utils.billing import day_bill, payment

STAMP = int(time.time())
USERNAME_A = 'billing-daybill-a-%d' % STAMP
USERNAME_B = 'billing-daybill-b-%d' % STAMP
DATE = '2026-11-15'


def _cleanup_user(username):
    user = db.session.query(MyUser).filter_by(username=username).first()
    if user is not None:
        db.session.query(Bill).filter(Bill.user_id == user.id).delete(synchronize_session=False)
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
        db.session.query(MyUser).filter(MyUser.id == user.id).delete()
        db.session.commit()
    return user


def _make_user(username):
    user = MyUser(username=username, email='%s@example.com' % username, active=True,
                  first_name=username, last_name=username, balance='{}')
    db.session.add(user)
    db.session.commit()
    return user


def _row(pod, user, minutes=60, cpu_h=2.0, mem_h=4.0, gpu_h=1.0, cost=1.0, namespace='pipeline'):
    return {
        'pod': pod, 'namespace': namespace, 'minutes': minutes,
        'cpu_core_hours': cpu_h, 'ram_gb_hours': mem_h, 'gpu_hours': gpu_h,
        'cpu_cost': 0.0, 'ram_cost': 0.0, 'gpu_cost': 0.0, 'total_cost': cost,
        'user': user, 'project': 'team-a', 'pod_type': 'task', 'labels': {},
    }


DAY_ROWS = [
    _row('p1', USERNAME_A, minutes=60, cost=1.0),
    _row('p2', USERNAME_A, minutes=90, gpu_h=0.0, cost=2.5),
    _row('p3', USERNAME_B, minutes=60, gpu_h=0.0, cost=1.0),
]


class DayBillTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Bill.__table__])
        for name in (USERNAME_A, USERNAME_B):
            _cleanup_user(name)
        cls.user_a = _make_user(USERNAME_A)
        cls.user_b = _make_user(USERNAME_B)

    @classmethod
    def tearDownClass(cls):
        db.session.rollback()
        db.session.query(Bill).filter(Bill.user_id.in_([cls.user_a.id, cls.user_b.id])).delete(
            synchronize_session=False)
        db.session.commit()
        for name in (USERNAME_A, USERNAME_B):
            _cleanup_user(name)

    def setUp(self):
        db.session.rollback()
        db.session.query(Bill).filter(Bill.user_id.in_([self.user_a.id, self.user_b.id])).delete(
            synchronize_session=False)
        db.session.commit()

    def test_generate_creates_bill_with_pod_details(self):
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=DAY_ROWS):
            bills = day_bill.generate_day_bills(DATE, user_id=self.user_a.id)
        self.assertEqual(len(bills), 1)
        bill = bills[0]
        self.assertEqual(bill.user_id, self.user_a.id)
        self.assertEqual(bill.bill_type, 'day_bill')
        self.assertEqual(bill.date, DATE)
        self.assertEqual(bill.status, 'unpaid')
        self.assertEqual(bill.bill_id, 'DB20261115-%s' % self.user_a.id)
        self.assertEqual(float(bill.amount), 3.5)
        details = json.loads(bill.details)
        self.assertEqual(len(details), 2)
        self.assertEqual({item['pod'] for item in details}, {'p1', 'p2'})
        self.assertEqual(details[0]['hours'], 1.0)
        self.assertEqual(round(sum(item['cost'] for item in details), 2), 3.5)
        self.assertEqual(bill.expand_dict['bill_type'], 'day_bill')
        self.assertEqual(bill.expand_dict['source'], 'opencost')
        self.assertEqual(bill.expand_dict['pod_count'], 2)

    def test_generate_is_idempotent_per_user_and_date(self):
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=DAY_ROWS):
            first = day_bill.generate_day_bills(DATE, user_id=self.user_a.id)
            second = day_bill.generate_day_bills(DATE, user_id=self.user_a.id)
        self.assertEqual(first[0].id, second[0].id)
        count = db.session.query(Bill).filter(Bill.user_id == self.user_a.id, Bill.date == DATE).count()
        self.assertEqual(count, 1)

    def test_generate_all_users(self):
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=DAY_ROWS):
            bills = day_bill.generate_day_bills(DATE)
        by_user = {bill.user_id: bill for bill in bills}
        self.assertEqual(set(by_user), {self.user_a.id, self.user_b.id})
        self.assertEqual(float(by_user[self.user_b.id].amount), 1.0)

    def test_existing_bill_not_overwritten(self):
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=DAY_ROWS):
            bills = day_bill.generate_day_bills(DATE, user_id=self.user_a.id)
        bills[0].amount = '99'
        db.session.commit()
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=DAY_ROWS):
            again = day_bill.generate_day_bills(DATE, user_id=self.user_a.id)
        self.assertEqual(again[0].amount, '99')

    def test_unknown_username_rows_skipped(self):
        rows = [_row('p9', 'ghost-user-%s' % STAMP)]
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=rows):
            bills = day_bill.generate_day_bills(DATE)
        self.assertEqual(bills, [])

    def test_no_usage_returns_empty(self):
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=[]):
            self.assertEqual(day_bill.generate_day_bills(DATE), [])

    def test_details_overflow_keeps_full_details_in_expand(self):
        rows = [_row('p%02d' % i, USERNAME_A, cost=0.1) for i in range(40)]
        with mock.patch('myapp.utils.billing.metering.day_usage', return_value=rows):
            bills = day_bill.generate_day_bills(DATE, user_id=self.user_a.id)
        bill = bills[0]
        self.assertLessEqual(len(bill.details), day_bill.DETAILS_MAX_LEN)
        parsed = json.loads(bill.details)
        self.assertTrue(parsed['truncated'])
        self.assertEqual(parsed['total'], 40)
        self.assertEqual(len(bill.expand_dict['details_full']), 40)

    def test_opencost_failure_propagates(self):
        with mock.patch('myapp.utils.billing.metering.day_usage',
                        side_effect=MyappException('OpenCost 不可达')):
            with self.assertRaises(MyappException):
                day_bill.generate_day_bills(DATE)


class PaymentTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Bill.__table__])
        for name in (USERNAME_A, USERNAME_B):
            _cleanup_user(name)
        cls.user_a = _make_user(USERNAME_A)
        cls.user_b = _make_user(USERNAME_B)

    @classmethod
    def tearDownClass(cls):
        db.session.rollback()
        db.session.query(Bill).filter(Bill.user_id.in_([cls.user_a.id, cls.user_b.id])).delete(
            synchronize_session=False)
        db.session.commit()
        for name in (USERNAME_A, USERNAME_B):
            _cleanup_user(name)

    def setUp(self):
        db.session.rollback()
        db.session.query(Bill).filter(Bill.user_id.in_([self.user_a.id, self.user_b.id])).delete(
            synchronize_session=False)
        owner_a = db.session.query(MyUser).filter(MyUser.id == self.user_a.id).first()
        owner_b = db.session.query(MyUser).filter(MyUser.id == self.user_b.id).first()
        owner_a.balance = '{"balance": 100}'
        owner_b.balance = '{"balance": 100}'
        db.session.commit()
        self.user_a = owner_a
        self.user_b = owner_b

    def _bill(self, amount='10', status='unpaid', bill_type='day_bill', user=None,
              discount='0', voucher='0'):
        bill = Bill(user_id=(user or self.user_a).id, bill_id='DB-pay-%s' % time.time(), status=status,
                    date=DATE, amount=amount, discount_amount=discount, voucher=voucher,
                    balance_payment='0', details='[]', expand=json.dumps({'bill_type': bill_type}))
        db.session.add(bill)
        db.session.commit()
        return bill

    def test_pay_deducts_balance_and_marks_paid(self):
        bill = self._bill('10')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            result = payment.pay_bill_by_balance(bill.id, self.user_a)
        self.assertTrue(result['paid'])
        self.assertEqual(result['balance'], 90.0)
        self.assertEqual(self.user_a.get_balance(), 90.0)
        db.session.refresh(bill)
        self.assertEqual(bill.status, 'paid')
        self.assertEqual(bill.balance_payment, '10.0')
        self.assertTrue(bill.expand_dict.get('paid_at'))

    def test_pay_is_idempotent(self):
        bill = self._bill('10')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            payment.pay_bill_by_balance(bill.id, self.user_a)
            again = payment.pay_bill_by_balance(bill.id, self.user_a)
        self.assertFalse(again['paid'])
        self.assertEqual(self.user_a.get_balance(), 90.0)

    def test_payable_amount_minus_discount_and_voucher(self):
        bill = self._bill('10', discount='2', voucher='1')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            result = payment.pay_bill_by_balance(bill.id, self.user_a)
        self.assertEqual(result['amount'], 7.0)
        self.assertEqual(self.user_a.get_balance(), 93.0)

    def test_insufficient_balance_rejected(self):
        bill = self._bill('200')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            with self.assertRaises(MyappException) as ctx:
                payment.pay_bill_by_balance(bill.id, self.user_a)
        self.assertIn('余额不足', str(ctx.exception))
        db.session.refresh(bill)
        self.assertEqual(bill.status, 'unpaid')
        self.assertEqual(self.user_a.get_balance(), 100.0)

    def test_other_user_cannot_pay(self):
        bill = self._bill('10', user=self.user_b)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            with self.assertRaises(MyappException):
                payment.pay_bill_by_balance(bill.id, self.user_a)
        self.assertEqual(self.user_b.get_balance(), 100.0)

    def test_admin_can_pay_any_bill(self):
        admin = db.session.query(MyUser).filter_by(username='admin').first()
        bill = self._bill('10', user=self.user_b)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            result = payment.pay_bill_by_balance(bill.id, admin)
        self.assertTrue(result['paid'])
        self.assertEqual(self.user_b.get_balance(), 90.0)

    def test_recharge_order_cannot_be_paid_by_balance(self):
        bill = self._bill('10', bill_type='recharge')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            with self.assertRaises(MyappException):
                payment.pay_bill_by_balance(bill.id, self.user_a)

    def test_unknown_bill_raises(self):
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            with self.assertRaises(MyappException):
                payment.pay_bill_by_balance(-1, self.user_a)

    def test_pay_mirrors_lago_void_credits(self):
        bill = self._bill('10')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=True), \
             mock.patch('myapp.utils.billing.lago.void_credits') as void_credits:
            result = payment.pay_bill_by_balance(bill.id, self.user_a)
        self.assertTrue(result['paid'])
        void_credits.assert_called_once_with(self.user_a, 10.0, reference=bill.bill_id)

    def test_lago_failure_rolls_back_local_deduct(self):
        bill = self._bill('10')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=True), \
             mock.patch('myapp.utils.billing.lago.void_credits',
                        side_effect=MyappException('Lago 不可达')):
            with self.assertRaises(MyappException):
                payment.pay_bill_by_balance(bill.id, self.user_a)
        db.session.refresh(bill)
        self.assertEqual(bill.status, 'unpaid')
        self.assertEqual(self.user_a.get_balance(), 100.0)


if __name__ == '__main__':
    unittest.main()
