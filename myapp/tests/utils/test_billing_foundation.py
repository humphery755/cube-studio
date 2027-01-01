"""计费基础（WP-0）：Pod 计量计价、Bill 账单模型、MyUser 余额读写。"""
import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf, db
from myapp.models.model_bill import Bill
from myapp.models.model_pod import Pod
from myapp.security import MyUser

USERNAME = 'billing-foundation-test'


def _make_user():
    user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                  first_name=USERNAME, last_name=USERNAME, balance='{}')
    db.session.add(user)
    db.session.commit()
    return user


def _cleanup_user():
    user = db.session.query(MyUser).filter_by(username=USERNAME).first()
    if user is not None:
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
        db.session.query(MyUser).filter(MyUser.id == user.id).delete()
        db.session.commit()


class PodPriceTest(unittest.TestCase):

    def _pod(self, start, end, resource='{"cpu": 2, "memory": 4, "gpu": 1}'):
        return Pod(name='p', resource=resource, start_time=start, end_time=end)

    def test_duration_hours(self):
        pod = self._pod('2027-01-01 00:00:00', '2027-01-01 02:30:00')
        self.assertEqual(pod.duration_hours, 2.5)

    def test_duration_zero_without_start(self):
        self.assertEqual(self._pod('', '2027-01-01 02:30:00').duration_hours, 0.0)

    def test_running_pod_uses_now(self):
        start = (datetime.datetime.now() - datetime.timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
        hours = self._pod(start, '').duration_hours
        self.assertGreater(hours, 0.95)
        self.assertLess(hours, 1.05)

    def test_price_with_price_fun(self):
        pod = self._pod('2027-01-01 00:00:00', '2027-01-01 02:00:00')
        with mock.patch.dict(conf, {'PRICE_FUN': lambda p: 3.0}):
            self.assertEqual(pod.price, 6.0)

    def test_price_uses_pod_resource(self):
        pod = self._pod('2027-01-01 00:00:00', '2027-01-01 01:00:00', '{"cpu": 2, "memory": 4, "gpu": 1}')

        def price_fun(p):
            resource = p.resource_dict
            return 16 * float(resource.get('gpu', 0)) + 0.075 * float(resource.get('cpu', 0))

        with mock.patch.dict(conf, {'PRICE_FUN': price_fun}):
            self.assertEqual(pod.price, 16.15)

    def test_price_zero_without_price_fun(self):
        pod = self._pod('2027-01-01 00:00:00', '2027-01-01 02:00:00')
        with mock.patch.dict(conf):
            conf.pop('PRICE_FUN', None)
            self.assertEqual(pod.price, 0)

    def test_price_fun_exception_propagates(self):
        pod = self._pod('2027-01-01 00:00:00', '2027-01-01 02:00:00')

        def broken(p):
            raise RuntimeError('计价函数错误')

        with mock.patch.dict(conf, {'PRICE_FUN': broken}):
            with self.assertRaises(RuntimeError):
                pod.price

    def test_resource_dict_invalid_raises(self):
        with self.assertRaises(ValueError):
            self._pod('2027-01-01 00:00:00', '', 'not-json').resource_dict


class BillModelTest(unittest.TestCase):

    def test_bill_type_from_expand(self):
        self.assertEqual(Bill(expand='{"bill_type": "day_bill"}').bill_type, 'day_bill')

    def test_bill_type_empty(self):
        self.assertEqual(Bill(expand='{}').bill_type, '')
        self.assertEqual(Bill(expand=None).bill_type, '')

    def test_invalid_expand_raises(self):
        with self.assertRaises(ValueError):
            Bill(expand='not-json').expand_dict


class UserBalanceTest(unittest.TestCase):

    def setUp(self):
        _cleanup_user()
        self.user = _make_user()
        self.addCleanup(_cleanup_user)

    def test_default_balance_zero(self):
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_add_and_deduct(self):
        self.assertEqual(self.user.add_balance(10.5), 10.5)
        self.assertEqual(self.user.get_balance(), 10.5)
        self.assertEqual(self.user.deduct_balance(3.25), 7.25)
        self.assertEqual(self.user.get_balance(), 7.25)

    def test_deduct_insufficient_raises(self):
        self.user.add_balance(5)
        with self.assertRaises(ValueError):
            self.user.deduct_balance(5.01)
        self.assertEqual(self.user.get_balance(), 5.0)

    def test_negative_amount_rejected(self):
        with self.assertRaises(ValueError):
            self.user.add_balance(-1)
        with self.assertRaises(ValueError):
            self.user.deduct_balance(-1)

    def test_balance_persisted_as_json(self):
        self.user.add_balance(1)
        db.session.commit()
        reloaded = db.session.query(MyUser).filter_by(username=USERNAME).first()
        self.assertEqual(reloaded.get_balance(), 1.0)


if __name__ == '__main__':
    unittest.main()
