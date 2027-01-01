"""WP-B1 计费视图：OpenCost 只读计量适配、账单详情与余额支付、发票申请/审批（Lago 开具）、充值端点。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_bill_recharge.py'
"""
import datetime
import json
import os
import re
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g

from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.models.model_invoice import Invoice
from myapp.security import MyUser
from myapp.utils.billing import recharge
from myapp.views.view_bill import Bill_ModelView, Bill_Filter
from myapp.views.view_invoice import Invoice_Filter, Invoice_ModelView, create_invoice_apply
from myapp.views.view_recharge import Recharge_ModelView

STAMP = int(time.time())
USERNAME_A = 'billing-view-a-%d' % STAMP
USERNAME_B = 'billing-view-b-%d' % STAMP
DATE = '2026-11-15'
BASE_CONF = {
    'OFFLINE_PAYMENT_PREFIX': 'CS',
    'OFFLINE_PAYMENT_ACCOUNT': {'account_name': '示例科技有限公司', 'bank_name': '示例银行', 'account_no': '62220000'},
    'LAGO_API_URL': '',
    'LAGO_API_KEY': '',
}
POD_ROWS = [
    {'pod': 'pod-a', 'cluster': 'dev', 'namespace': 'pipeline', 'pod_type': 'task', 'user': USERNAME_A,
     'project': 'team-a', 'cpu_core_hours': 2.0, 'ram_gb_hours': 4.0, 'gpu_hours': 1.0,
     'total_cost': 16.5, 'window_start': '2026-11-14T16:00:00Z', 'window_end': '2026-11-15T16:00:00Z'},
    {'pod': 'pod-b', 'cluster': 'dev', 'namespace': 'jupyter', 'pod_type': 'notebook', 'user': USERNAME_B,
     'project': 'team-b', 'cpu_core_hours': 1.0, 'ram_gb_hours': 2.0, 'gpu_hours': 0.0,
     'total_cost': 0.5, 'window_start': '2026-11-14T16:00:00Z', 'window_end': '2026-11-15T16:00:00Z'},
]


def _cleanup_user(username):
    user = db.session.query(MyUser).filter_by(username=username).first()
    if user is not None:
        db.session.query(Bill).filter(Bill.user_id == user.id).delete(synchronize_session=False)
        db.session.query(Invoice).filter(Invoice.created_by_fk == user.id).delete(synchronize_session=False)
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


def _error_body(resp):
    body = resp.data.decode('utf-8')
    return json.loads(body)


class ViewBase(unittest.TestCase):
    """视图测试注意：app.test_request_context 退出会触发 flask-sqlalchemy db.session.remove()，
    会话内对象随之 detached；跨上下文断言一律重新查询。"""

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[Bill.__table__, Invoice.__table__])
        for name in (USERNAME_A, USERNAME_B):
            _cleanup_user(name)
        cls.user_a_id = _make_user(USERNAME_A).id
        cls.user_b_id = _make_user(USERNAME_B).id
        cls.admin_id = db.session.query(MyUser.id).filter_by(username='admin').scalar()

    @classmethod
    def tearDownClass(cls):
        db.session.rollback()
        uids = [cls.user_a_id, cls.user_b_id]
        db.session.query(Bill).filter(Bill.user_id.in_(uids)).delete(synchronize_session=False)
        db.session.query(Invoice).filter(Invoice.created_by_fk.in_(uids)).delete(synchronize_session=False)
        db.session.commit()
        for name in (USERNAME_A, USERNAME_B):
            _cleanup_user(name)

    def setUp(self):
        db.session.rollback()
        uids = [self.user_a_id, self.user_b_id]
        db.session.query(Bill).filter(Bill.user_id.in_(uids)).delete(synchronize_session=False)
        db.session.query(Invoice).filter(Invoice.created_by_fk.in_(uids)).delete(synchronize_session=False)
        db.session.query(MyUser).filter(MyUser.id.in_(uids)).update(
            {'balance': '{"balance": 100}'}, synchronize_session=False)
        db.session.commit()

    def _user(self, uid):
        """在当前会话（请求上下文内）取用户对象。"""
        return db.session.query(MyUser).get(uid)

    def _balance(self, uid):
        db.session.rollback()
        return db.session.query(MyUser).get(uid).get_balance()

    def _bill(self, user_id, amount='10', status='unpaid', bill_type='day_bill', details='[]'):
        bill = Bill(user_id=user_id, bill_id='DB20261115-%s-%s' % (user_id, time.time()), status=status,
                    date=DATE, amount=amount, discount_amount='0', voucher='0', balance_payment='0',
                    details=details, expand=json.dumps({'bill_type': bill_type}))
        db.session.add(bill)
        db.session.commit()
        return bill.id


class PodViewTest(ViewBase):

    def _query_list(self, user, query_string=''):
        from myapp.views.view_pod import Pod_ModelView
        with app.test_request_context('/pod_modelview/api/' + query_string):
            g.user = user
            with mock.patch('myapp.views.view_pod.metering.pod_rows', return_value=POD_ROWS) as pod_rows:
                api = Pod_ModelView()
                count, rows = api.query_list('pod', 'asc', 0, 10)
        return count, rows, pod_rows

    def test_non_admin_sees_only_own_allocation_rows(self):
        count, rows, pod_rows = self._query_list(SimpleNamespace(username=USERNAME_A, is_admin=lambda: False))
        self.assertEqual(count, 1)
        self.assertEqual(rows[0]['pod'], 'pod-a')
        pod_rows.assert_called_once_with('today')

    def test_admin_sees_all_rows(self):
        count, rows, _ = self._query_list(SimpleNamespace(username='admin', is_admin=lambda: True))
        self.assertEqual(count, 2)
        self.assertEqual({row['pod'] for row in rows}, {'pod-a', 'pod-b'})

    def test_window_arg_passed_to_opencost(self):
        count, rows, pod_rows = self._query_list(
            SimpleNamespace(username='admin', is_admin=lambda: True), '?window=yesterday')
        self.assertEqual(count, 2)
        pod_rows.assert_called_once_with('yesterday')

    def test_pod_view_is_read_only(self):
        from myapp.views.view_pod import Pod_ModelView
        self.assertEqual(set(Pod_ModelView.base_permissions), {'can_list', 'can_show'})

    def test_opencost_failure_returns_explicit_error(self):
        from myapp.views.view_pod import Pod_ModelView
        with app.test_request_context('/pod_modelview/api/'):
            g.user = SimpleNamespace(username='admin', is_admin=lambda: True)
            with mock.patch('myapp.views.view_pod.metering.pod_rows',
                            side_effect=MyappException('OpenCost 不可达')):
                resp = Pod_ModelView().api_list()
        self.assertEqual(resp.status_code, 400)
        body = _error_body(resp)
        self.assertEqual(body['status'], 1)
        self.assertIn('OpenCost', body['message'])


class BillViewTest(ViewBase):

    def test_detail_returns_pod_details_and_summary(self):
        details = [{'pod': 'p1', 'hours': 1.0, 'cost': 2.0}, {'pod': 'p2', 'hours': 0.5, 'cost': 1.0}]
        bill_id = self._bill(self.user_a_id, amount='5', details=json.dumps(details))
        with app.test_request_context('/bill_modelview/api/detail/%s' % bill_id):
            g.user = self._user(self.user_a_id)
            result = Bill_ModelView().detail(bill_id)
        self.assertEqual(result['status'], 0)
        self.assertEqual(result['result']['bill_type'], 'day_bill')
        self.assertEqual(result['result']['details'], details)
        self.assertEqual(result['result']['summary']['payable'], 5.0)
        self.assertEqual(result['result']['summary']['pod_count'], 2)

    def test_detail_hides_other_users_bill(self):
        bill_id = self._bill(self.user_b_id, amount='5')
        with app.test_request_context('/bill_modelview/api/detail/%s' % bill_id):
            g.user = self._user(self.user_a_id)
            resp = Bill_ModelView().detail(bill_id)
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(_error_body(resp)['status'], 1)

    def test_detail_admin_can_view_others(self):
        bill_id = self._bill(self.user_b_id, amount='5')
        with app.test_request_context('/bill_modelview/api/detail/%s' % bill_id):
            g.user = self._user(self.admin_id)
            result = Bill_ModelView().detail(bill_id)
        self.assertEqual(result['status'], 0)

    def test_detail_requires_login(self):
        bill_id = self._bill(self.user_a_id, amount='5')
        with app.test_request_context('/bill_modelview/api/detail/%s' % bill_id):
            g.user = None
            resp = Bill_ModelView().detail(bill_id)
        self.assertEqual(resp.status_code, 401)

    def test_bill_filter_scopes_non_admin(self):
        bill_a = self._bill(self.user_a_id, amount='1')
        bill_b = self._bill(self.user_b_id, amount='1')
        with app.test_request_context('/bill_modelview/api/'):
            g.user = self._user(self.user_a_id)
            rows = Bill_Filter('id', SimpleNamespace(obj=Bill)).apply(db.session.query(Bill), None).all()
        ids = {row.id for row in rows}
        self.assertIn(bill_a, ids)
        self.assertNotIn(bill_b, ids)

    def test_pay_action_pays_selected_bills(self):
        bill_id = self._bill(self.user_a_id, amount='5')
        with app.test_request_context('/bill_modelview/api/'):
            g.user = self._user(self.user_a_id)
            bill = db.session.query(Bill).get(bill_id)
            with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
                result = json.loads(Bill_ModelView().pay([bill]))
        self.assertTrue(result[0]['paid'])
        self.assertEqual(self._balance(self.user_a_id), 95.0)

    def test_pay_action_reports_insufficient_balance(self):
        bill_id = self._bill(self.user_a_id, amount='500')
        with app.test_request_context('/bill_modelview/api/'):
            g.user = self._user(self.user_a_id)
            bill = db.session.query(Bill).get(bill_id)
            with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
                result = json.loads(Bill_ModelView().pay([bill]))
        self.assertFalse(result[0]['paid'])
        self.assertIn('余额', result[0]['message'])


class InvoiceViewTest(ViewBase):

    def _apply_payload(self, **kw):
        payload = {'header': '示例公司', 'content': '技术服务费', 'amount': '100', 'method': '电子发票',
                   'property': '增值税普通发票'}
        payload.update(kw)
        return payload

    def _apply(self, user_id):
        with app.test_request_context('/invoice_modelview/api/apply', method='POST',
                                      json=self._apply_payload()):
            g.user = self._user(user_id)
            resp = Invoice_ModelView().apply()
        self.assertEqual(resp['status'], 0)
        return resp['result']['id']

    def test_apply_creates_pending_invoice(self):
        invoice_id = self._apply(self.user_a_id)
        row = db.session.query(Invoice).get(invoice_id)
        self.assertEqual(row.status, 'pending')
        self.assertEqual(row.created_by_fk, self.user_a_id)
        self.assertEqual(row.amount, '100.0')
        self.assertTrue(row.apply_date)

    def test_apply_rejects_missing_header_or_bad_amount(self):
        with app.test_request_context('/invoice_modelview/api/apply', method='POST',
                                      json=self._apply_payload(header='')):
            g.user = self._user(self.user_a_id)
            resp = Invoice_ModelView().apply()
        self.assertEqual(resp.status_code, 400)
        with app.test_request_context('/invoice_modelview/api/apply', method='POST',
                                      json=self._apply_payload(amount='0')):
            g.user = self._user(self.user_a_id)
            resp = Invoice_ModelView().apply()
        self.assertEqual(resp.status_code, 400)
        db.session.rollback()
        self.assertEqual(db.session.query(Invoice).filter(Invoice.created_by_fk == self.user_a_id).count(), 0)

    def test_admin_approve_creates_lago_invoice(self):
        invoice_id = self._apply(self.user_a_id)
        with app.test_request_context('/invoice_modelview/api/'):
            g.user = self._user(self.admin_id)
            invoice = db.session.query(Invoice).get(invoice_id)
            with mock.patch('myapp.utils.billing.lago.create_invoice',
                            return_value={'lago_id': 'lago-inv-1', 'number': 'INV-1'}) as create:
                result = json.loads(Invoice_ModelView().approve([invoice]))
        self.assertTrue(result[0]['ok'])
        create.assert_called_once()
        self.assertEqual(create.call_args.args[1], '技术服务费')
        self.assertEqual(create.call_args.args[2], 10000)
        db.session.rollback()
        row = db.session.query(Invoice).get(invoice_id)
        self.assertEqual(row.status, 'approved')
        self.assertEqual(row.expand_dict['lago_invoice_id'], 'lago-inv-1')
        self.assertEqual(row.expand_dict['lago_invoice_number'], 'INV-1')

    def test_approve_without_lago_configured_keeps_pending(self):
        invoice_id = self._apply(self.user_a_id)
        with app.test_request_context('/invoice_modelview/api/'):
            g.user = self._user(self.admin_id)
            invoice = db.session.query(Invoice).get(invoice_id)
            with mock.patch.dict(conf, {'LAGO_API_URL': '', 'LAGO_API_KEY': ''}):
                result = json.loads(Invoice_ModelView().approve([invoice]))
        self.assertFalse(result[0]['ok'])
        self.assertIn('LAGO_API_URL', result[0]['message'])
        db.session.rollback()
        self.assertEqual(db.session.query(Invoice).get(invoice_id).status, 'pending')

    def test_non_admin_approve_rejected(self):
        invoice_id = self._apply(self.user_a_id)
        with app.test_request_context('/invoice_modelview/api/'):
            g.user = self._user(self.user_a_id)
            invoice = db.session.query(Invoice).get(invoice_id)
            result = json.loads(Invoice_ModelView().approve([invoice]))
        self.assertFalse(result[0]['ok'])
        db.session.rollback()
        self.assertEqual(db.session.query(Invoice).get(invoice_id).status, 'pending')

    def test_approve_only_pending(self):
        invoice_id = self._apply(self.user_a_id)
        with app.test_request_context('/invoice_modelview/api/'):
            g.user = self._user(self.admin_id)
            with mock.patch('myapp.utils.billing.lago.create_invoice',
                            return_value={'lago_id': 'l1', 'number': 'N1'}):
                Invoice_ModelView().approve([db.session.query(Invoice).get(invoice_id)])
                result = json.loads(Invoice_ModelView().approve([db.session.query(Invoice).get(invoice_id)]))
        self.assertFalse(result[0]['ok'])

    def test_reject_requires_reason_and_sets_rejected(self):
        invoice_id = self._apply(self.user_a_id)
        with app.test_request_context('/invoice_modelview/api/', method='POST', json={'rejection': ''}):
            g.user = self._user(self.admin_id)
            result = json.loads(Invoice_ModelView().reject([db.session.query(Invoice).get(invoice_id)]))
        self.assertFalse(result[0]['ok'])
        db.session.rollback()
        self.assertEqual(db.session.query(Invoice).get(invoice_id).status, 'pending')
        with app.test_request_context('/invoice_modelview/api/', method='POST',
                                      json={'rejection': '抬头与纳税人识别号不一致'}):
            g.user = self._user(self.admin_id)
            result = json.loads(Invoice_ModelView().reject([db.session.query(Invoice).get(invoice_id)]))
        self.assertTrue(result[0]['ok'])
        db.session.rollback()
        row = db.session.query(Invoice).get(invoice_id)
        self.assertEqual(row.status, 'rejected')
        self.assertEqual(row.rejection, '抬头与纳税人识别号不一致')

    def test_invoice_filter_scopes_non_admin_to_own(self):
        inv_a = self._apply(self.user_a_id)
        inv_b = self._apply(self.user_b_id)
        with app.test_request_context('/invoice_modelview/api/'):
            g.user = self._user(self.user_a_id)
            ids = {row.id for row in
                   Invoice_Filter('id', SimpleNamespace(obj=Invoice)).apply(db.session.query(Invoice), None).all()}
        self.assertIn(inv_a, ids)
        self.assertNotIn(inv_b, ids)

    def test_lago_invoices_endpoint(self):
        with app.test_request_context('/invoice_modelview/api/lago_invoices'):
            g.user = self._user(self.user_a_id)
            user = self._user(self.user_a_id)
            with mock.patch('myapp.utils.billing.lago.list_invoices',
                            return_value=[{'lago_id': 'inv-1'}]) as list_invoices:
                result = Invoice_ModelView().lago_invoices()
        self.assertEqual(result['status'], 0)
        self.assertEqual(result['result'], [{'lago_id': 'inv-1'}])
        self.assertEqual(list_invoices.call_args.kwargs['user'].id, user.id)


class RechargeViewTest(ViewBase):

    def test_account(self):
        with app.test_request_context('/recharge_modelview/api/account'):
            g.user = self._user(self.user_a_id)
            with mock.patch.dict(conf, BASE_CONF):
                result = Recharge_ModelView().account()
        self.assertEqual(result['status'], 0)
        self.assertEqual(result['result']['balance'], 100.0)
        self.assertEqual(result['result']['remark_code'], 'CS%s%s' % (USERNAME_A, self.user_a_id))
        self.assertEqual(result['result']['bank_account']['account_no'], '62220000')
        self.assertFalse(result['result']['lago_enabled'])

    def test_account_requires_login(self):
        with app.test_request_context('/recharge_modelview/api/account'):
            g.user = None
            resp = Recharge_ModelView().account()
        self.assertEqual(resp.status_code, 401)

    def test_order_create_offline(self):
        with app.test_request_context('/recharge_modelview/api/order/create', method='POST',
                                      json={'amount': 100, 'channel': 'offline'}):
            g.user = self._user(self.user_a_id)
            with mock.patch.dict(conf, BASE_CONF):
                result = Recharge_ModelView().order_create()
        self.assertEqual(result['status'], 0)
        self.assertTrue(re.match(r'^RC\d{20}$', result['result']['order_id']))
        self.assertEqual(result['result']['pay_info']['remark_code'], 'CS%s%s' % (USERNAME_A, self.user_a_id))
        self.assertEqual(result['result']['status'], 'unpaid')

    def test_order_create_invalid_amount_rejected(self):
        with app.test_request_context('/recharge_modelview/api/order/create', method='POST',
                                      json={'amount': -1, 'channel': 'offline'}):
            g.user = self._user(self.user_a_id)
            with mock.patch.dict(conf, BASE_CONF):
                resp = Recharge_ModelView().order_create()
        self.assertEqual(resp.status_code, 400)

    def test_order_create_requires_login(self):
        with app.test_request_context('/recharge_modelview/api/order/create', method='POST',
                                      json={'amount': 10, 'channel': 'offline'}):
            g.user = None
            resp = Recharge_ModelView().order_create()
        self.assertEqual(resp.status_code, 401)

    def _create_offline_order(self, user_id, amount):
        with app.test_request_context('/recharge_modelview/api/order/create', method='POST',
                                      json={'amount': amount, 'channel': 'offline'}):
            g.user = self._user(user_id)
            with mock.patch.dict(conf, BASE_CONF):
                return Recharge_ModelView().order_create()['result']['order_id']

    def test_order_status_scoped_to_owner(self):
        order_id = self._create_offline_order(self.user_b_id, 20)
        with app.test_request_context('/recharge_modelview/api/order/status/%s' % order_id):
            g.user = self._user(self.user_b_id)
            result = Recharge_ModelView().order_status(order_id)
        self.assertEqual(result['status'], 0)
        self.assertEqual(result['result']['amount'], 20.0)
        with app.test_request_context('/recharge_modelview/api/order/status/%s' % order_id):
            g.user = self._user(self.user_a_id)
            resp = Recharge_ModelView().order_status(order_id)
        self.assertEqual(resp.status_code, 404)

    def test_order_confirm_requires_admin(self):
        order_id = self._create_offline_order(self.user_a_id, 30)
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            with app.test_request_context('/recharge_modelview/api/order/confirm/%s' % order_id, method='POST'):
                g.user = self._user(self.user_a_id)
                resp = Recharge_ModelView().order_confirm(order_id)
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(self._balance(self.user_a_id), 100.0)
            with app.test_request_context('/recharge_modelview/api/order/confirm/%s' % order_id, method='POST'):
                g.user = self._user(self.admin_id)
                result = Recharge_ModelView().order_confirm(order_id)
            self.assertEqual(result['status'], 0)
            self.assertTrue(result['result']['settled'])
            self.assertEqual(self._balance(self.user_a_id), 130.0)
            with app.test_request_context('/recharge_modelview/api/order/confirm/%s' % order_id, method='POST'):
                g.user = self._user(self.admin_id)
                result = Recharge_ModelView().order_confirm(order_id)
            self.assertFalse(result['result']['settled'])
            self.assertEqual(self._balance(self.user_a_id), 130.0)

    def test_notify_endpoint_settles_wechat_order(self):
        with app.test_request_context('/recharge_modelview/api/order/create', method='POST',
                                      json={'amount': 25, 'channel': 'wechat'}):
            g.user = self._user(self.user_a_id)
            with mock.patch.dict(conf, BASE_CONF), \
                 mock.patch('myapp.utils.billing.recharge.pay_wechat.create_native_pay',
                            return_value={'code_url': 'weixin://wxpay/bizpayurl?pr=abc'}):
                created = Recharge_ModelView().order_create()
        order_id = created['result']['order_id']
        body = json.dumps({'id': 'evt', 'event_type': 'TRANSACTION.SUCCESS'})
        with mock.patch('myapp.utils.billing.lago.lago_enabled', return_value=False):
            with app.test_request_context('/recharge_modelview/api/notify/wechat', method='POST',
                                          data=body, content_type='application/json',
                                          headers={'Wechatpay-Signature': 'sig'}):
                with mock.patch('myapp.utils.billing.recharge.pay_wechat.parse_notify',
                                return_value={'order_id': order_id, 'amount': 25.0, 'paid': True}) as parse:
                    result = Recharge_ModelView().notify('wechat')
            self.assertEqual(result['status'], 0)
            self.assertTrue(result['result']['settled'])
            self.assertEqual(self._balance(self.user_a_id), 125.0)
            self.assertEqual(parse.call_args.args[1], body)

    def test_notify_bad_signature_rejected(self):
        with app.test_request_context('/recharge_modelview/api/notify/wechat', method='POST',
                                      data='{"raw": true}', content_type='application/json'):
            with mock.patch('myapp.utils.billing.recharge.pay_wechat.parse_notify',
                            side_effect=MyappException('微信支付回调验签失败')):
                resp = Recharge_ModelView().notify('wechat')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(_error_body(resp)['status'], 1)


if __name__ == '__main__':
    unittest.main()
