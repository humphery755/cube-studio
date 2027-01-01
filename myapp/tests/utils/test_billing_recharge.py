"""WP-B1 账户充值：订单号、渠道（微信/支付宝 SDK 适配 + 对公汇款）、幂等入账（本地账本 + Lago 镜像）、回调。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_billing_recharge.py'
"""
import datetime
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.security import MyUser
from myapp.utils.billing import recharge

STAMP = int(time.time())
USERNAME = 'billing-recharge-%d' % STAMP
BASE_CONF = {
    'OFFLINE_PAYMENT_PREFIX': 'CS',
    'OFFLINE_PAYMENT_ACCOUNT': {'account_name': '示例科技有限公司', 'bank_name': '示例银行', 'account_no': '62220000'},
    'LAGO_API_URL': '',
    'LAGO_API_KEY': '',
}


def _cleanup_user(username):
    user = db.session.query(MyUser).filter_by(username=username).first()
    if user is not None:
        db.session.query(Bill).filter(Bill.user_id == user.id).delete(synchronize_session=False)
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
        db.session.query(MyUser).filter(MyUser.id == user.id).delete()
        db.session.commit()
    return user


class RechargeBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Bill.__table__])
        _cleanup_user(USERNAME)
        cls.user_id = None

    @classmethod
    def tearDownClass(cls):
        db.session.rollback()
        if cls.user_id:
            db.session.query(Bill).filter(Bill.user_id == cls.user_id).delete(synchronize_session=False)
            db.session.commit()
        _cleanup_user(USERNAME)

    def setUp(self):
        db.session.rollback()
        _cleanup_user(USERNAME)
        owner = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                       first_name=USERNAME, last_name=USERNAME, balance='{}')
        db.session.add(owner)
        db.session.commit()
        self.user = owner
        type(self).user_id = owner.id

    def tearDown(self):
        db.session.rollback()
        db.session.query(Bill).filter(Bill.user_id == self.user.id).delete(synchronize_session=False)
        db.session.commit()

    def _orders(self):
        return db.session.query(Bill).filter(Bill.user_id == self.user.id).all()

    def _offline_order(self, amount=100):
        with mock.patch.dict(conf, BASE_CONF):
            bill, _ = recharge.create_order(self.user, amount, 'offline')
        return bill

    def _wechat_order(self, amount=30):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.recharge.pay_wechat.create_native_pay',
                        return_value={'code_url': 'weixin://wxpay/bizpayurl?pr=abc'}):
            bill, _ = recharge.create_order(self.user, amount, 'wechat')
        return bill


class OrderIdAndAccountTest(RechargeBase):

    def test_order_id_format(self):
        order_id = recharge.generate_order_id(datetime.datetime(2026, 12, 1, 10, 30, 5))
        self.assertTrue(re.match(r'^RC20261201103005\d{6}$', order_id), order_id)
        self.assertEqual(len(order_id), 2 + 14 + 6)

    def test_remark_code_is_prefix_username_id(self):
        with mock.patch.dict(conf, {'OFFLINE_PAYMENT_PREFIX': 'CS'}):
            self.assertEqual(recharge.remark_code(self.user), 'CS%s%s' % (USERNAME, self.user.id))

    def test_account_info(self):
        self.user.balance = '{"balance": 12.5}'
        db.session.commit()
        with mock.patch.dict(conf, BASE_CONF):
            info = recharge.account_info(self.user)
        self.assertEqual(info['balance'], 12.5)
        self.assertEqual(info['remark_code'], 'CS%s%s' % (USERNAME, self.user.id))
        self.assertTrue(info['bank_account_configured'])
        self.assertEqual(info['bank_account']['account_no'], '62220000')
        self.assertFalse(info['lago_enabled'])


class CreateOrderTest(RechargeBase):

    def test_offline_order_returns_bank_account_and_remark_code(self):
        with mock.patch.dict(conf, BASE_CONF):
            bill, pay_info = recharge.create_order(self.user, 100, 'offline')
        self.assertEqual(bill.status, 'unpaid')
        self.assertEqual(bill.bill_type, 'recharge')
        self.assertEqual(bill.amount, '100.0')
        self.assertEqual(pay_info['remark_code'], 'CS%s%s' % (USERNAME, self.user.id))
        self.assertEqual(pay_info['bank_account']['account_no'], '62220000')
        self.assertEqual(bill.expand_dict['channel'], 'offline')
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_offline_without_bank_account_raises(self):
        with mock.patch.dict(conf, {'OFFLINE_PAYMENT_ACCOUNT': {}}):
            with self.assertRaises(MyappException):
                recharge.create_order(self.user, 100, 'offline')
        self.assertEqual(self._orders(), [])

    def test_wechat_order_uses_wechat_sdk_adapter(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.recharge.pay_wechat.create_native_pay',
                        return_value={'code_url': 'weixin://wxpay/bizpayurl?pr=abc'}) as create:
            bill, pay_info = recharge.create_order(self.user, 50.5, 'wechat')
        self.assertEqual(create.call_args.args[0], bill.bill_id)
        self.assertEqual(create.call_args.args[1], 50.5)
        self.assertEqual(pay_info['code_url'], 'weixin://wxpay/bizpayurl?pr=abc')
        self.assertEqual(pay_info['channel'], 'wechat')
        self.assertEqual(bill.expand_dict['pay_info']['code_url'], 'weixin://wxpay/bizpayurl?pr=abc')

    def test_alipay_order_uses_alipay_sdk_adapter(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.recharge.pay_alipay.create_precreate',
                        return_value={'qr_code': 'https://qr.alipay.com/abc'}) as create:
            bill, pay_info = recharge.create_order(self.user, 20, 'alipay')
        self.assertEqual(create.call_args.args[0], bill.bill_id)
        self.assertEqual(pay_info['qr_code'], 'https://qr.alipay.com/abc')
        self.assertEqual(pay_info['channel'], 'alipay')

    def test_channel_failure_raises_and_creates_no_order(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.recharge.pay_wechat.create_native_pay',
                        side_effect=MyappException('微信支付未配置')):
            with self.assertRaises(MyappException):
                recharge.create_order(self.user, 100, 'wechat')
        self.assertEqual(self._orders(), [])

    def test_invalid_channel_and_amount_rejected(self):
        with mock.patch.dict(conf, BASE_CONF):
            with self.assertRaises(MyappException):
                recharge.create_order(self.user, 100, 'paypal')
            with self.assertRaises(MyappException):
                recharge.create_order(self.user, 0, 'offline')
            with self.assertRaises(MyappException):
                recharge.create_order(self.user, -5, 'offline')
            with self.assertRaises(MyappException):
                recharge.create_order(self.user, 'abc', 'offline')
        self.assertEqual(self._orders(), [])


class SettleOrderTest(RechargeBase):

    def test_settle_adds_balance_once(self):
        bill = self._offline_order()
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            result = recharge.settle_order(bill.bill_id)
        self.assertTrue(result['settled'])
        self.assertEqual(result['balance'], 100.0)
        self.assertEqual(self.user.get_balance(), 100.0)

    def test_settle_twice_does_not_double_credit(self):
        bill = self._offline_order()
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            recharge.settle_order(bill.bill_id)
            again = recharge.settle_order(bill.bill_id)
        self.assertFalse(again['settled'])
        self.assertEqual(self.user.get_balance(), 100.0)

    def test_settle_mirrors_lago_wallet_topup(self):
        bill = self._offline_order(40)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=True), \
             mock.patch('myapp.utils.billing.lago.topup_wallet') as topup:
            recharge.settle_order(bill.bill_id)
        topup.assert_called_once_with(self.user, 40.0, reference=bill.bill_id)

    def test_settle_idempotent_does_not_call_lago_again(self):
        bill = self._offline_order(40)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=True), \
             mock.patch('myapp.utils.billing.lago.topup_wallet') as topup:
            recharge.settle_order(bill.bill_id)
            recharge.settle_order(bill.bill_id)
        self.assertEqual(topup.call_count, 1)

    def test_lago_failure_rolls_back_local_credit(self):
        bill = self._offline_order()
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=True), \
             mock.patch('myapp.utils.billing.lago.topup_wallet',
                        side_effect=MyappException('Lago 不可达')):
            with self.assertRaises(MyappException):
                recharge.settle_order(bill.bill_id)
        self.assertEqual(self.user.get_balance(), 0.0)
        db.session.refresh(bill)
        self.assertEqual(bill.status, 'unpaid')

    def test_confirm_offline_twice_credits_once(self):
        bill = self._offline_order()
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            recharge.confirm_offline_order(bill.bill_id)
            recharge.confirm_offline_order(bill.bill_id)
        self.assertEqual(self.user.get_balance(), 100.0)

    def test_settle_unknown_order_raises(self):
        with self.assertRaises(MyappException):
            recharge.settle_order('RC-nonexist')

    def test_settle_abnormal_status_raises(self):
        bill = self._offline_order()
        bill.status = 'closed'
        db.session.commit()
        with self.assertRaises(MyappException):
            recharge.settle_order(bill.bill_id)
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_confirm_rejects_non_offline_order(self):
        bill = self._wechat_order()
        with self.assertRaises(MyappException):
            recharge.confirm_offline_order(bill.bill_id)
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_order_status(self):
        bill = self._offline_order(66)
        status = recharge.order_status(bill.bill_id)
        self.assertEqual(status['status'], 'unpaid')
        self.assertEqual(status['amount'], 66.0)
        self.assertEqual(status['channel'], 'offline')
        with self.assertRaises(MyappException):
            recharge.order_status('RC-nonexist')


class NotifyTest(RechargeBase):

    def _notify(self, order_id, amount, paid=True, channel='wechat'):
        notice = {'order_id': order_id, 'amount': amount, 'paid': paid}
        if channel == 'wechat':
            with mock.patch('myapp.utils.billing.recharge.pay_wechat.parse_notify',
                            return_value=notice):
                return recharge.handle_notify('wechat', '{"raw": true}', headers={'Wechatpay-Signature': 'sig'})
        with mock.patch('myapp.utils.billing.recharge.pay_alipay.parse_notify', return_value=notice):
            return recharge.handle_notify('alipay', {'out_trade_no': order_id})

    def test_wechat_notify_settles(self):
        bill = self._wechat_order(25)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            result = self._notify(bill.bill_id, 25.0, channel='wechat')
        self.assertTrue(result['settled'])
        self.assertEqual(self.user.get_balance(), 25.0)

    def test_duplicate_notify_credits_once(self):
        bill = self._wechat_order(25)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            self._notify(bill.bill_id, 25.0)
            result = self._notify(bill.bill_id, 25.0)
        self.assertFalse(result['settled'])
        self.assertEqual(self.user.get_balance(), 25.0)

    def test_alipay_notify_settles(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.recharge.pay_alipay.create_precreate',
                        return_value={'qr_code': 'https://qr.alipay.com/abc'}):
            bill, _ = recharge.create_order(self.user, 12.3, 'alipay')
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            result = self._notify(bill.bill_id, 12.3, channel='alipay')
        self.assertTrue(result['settled'])
        self.assertEqual(self.user.get_balance(), 12.3)

    def test_non_paid_notify_ignored(self):
        bill = self._wechat_order(25)
        result = self._notify(bill.bill_id, 25.0, paid=False)
        self.assertFalse(result['settled'])
        self.assertEqual(result['status'], 'ignored')
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_amount_mismatch_rejected(self):
        bill = self._wechat_order(25)
        with self.assertRaises(MyappException):
            self._notify(bill.bill_id, 999.0)
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_channel_mismatch_rejected(self):
        bill = self._wechat_order(25)
        with self.assertRaises(MyappException):
            self._notify(bill.bill_id, 25.0, channel='alipay')
        self.assertEqual(self.user.get_balance(), 0.0)

    def test_offline_channel_notify_rejected(self):
        with self.assertRaises(MyappException):
            recharge.handle_notify('offline', {'order_id': 'x'})

    def test_missing_order_id_rejected(self):
        with self.assertRaises(MyappException):
            self._notify('', 10.0)

    def test_sdk_verification_failure_propagates(self):
        bill = self._wechat_order(25)
        with mock.patch('myapp.utils.billing.recharge.pay_wechat.parse_notify',
                        side_effect=MyappException('微信支付回调验签失败')):
            with self.assertRaises(MyappException):
                recharge.handle_notify('wechat', '{"raw": true}', headers={})
        self.assertEqual(self.user.get_balance(), 0.0)


if __name__ == '__main__':
    unittest.main()
