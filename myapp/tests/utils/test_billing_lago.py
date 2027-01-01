"""WP-B1 Lago 客户端（API v1）mock 单测：customer / wallet / wallet_transaction / invoice 请求形状与错误处理。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_billing_lago.py'
"""
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import requests

from myapp import conf
from myapp.exceptions import MyappException
from myapp.utils.billing import lago

CONF = {'LAGO_API_URL': 'http://lago-api.lago.svc:3000', 'LAGO_API_KEY': 'lago-key', 'BILLING_CURRENCY': 'CNY'}
USER = SimpleNamespace(id=7, username='alice', nickname='Alice', email='alice@example.com')


def _resp(payload, status=200):
    resp = mock.Mock(status_code=status, text=json.dumps(payload))
    resp.json.return_value = payload
    return resp


class LagoClientBase(unittest.TestCase):

    def _patch(self, responses):
        """按顺序返回 responses[(method, path_suffix)] or list；记录调用。"""
        calls = []
        queue = list(responses)

        def fake_request(method, url, **kwargs):
            calls.append({'method': method, 'url': url, **kwargs})
            return queue.pop(0)

        patcher = mock.patch('myapp.utils.billing.lago.requests.request', side_effect=fake_request)
        self.addCleanup(patcher.stop)
        patcher.start()
        return calls


class LagoConfigTest(unittest.TestCase):

    def test_lago_enabled(self):
        with mock.patch.dict(conf, CONF):
            self.assertTrue(lago.lago_enabled())
        with mock.patch.dict(conf, {'LAGO_API_URL': '', 'LAGO_API_KEY': ''}):
            self.assertFalse(lago.lago_enabled())

    def test_requires_config(self):
        with mock.patch.dict(conf, {'LAGO_API_URL': '', 'LAGO_API_KEY': ''}):
            with self.assertRaises(MyappException):
                lago.wallet_balance(USER)

    def test_unreachable_raises(self):
        with mock.patch.dict(conf, CONF), \
             mock.patch('myapp.utils.billing.lago.requests.request',
                        side_effect=requests.ConnectionError('refused')):
            with self.assertRaises(MyappException):
                lago.ensure_customer(USER)

    def test_http_error_raises(self):
        with mock.patch.dict(conf, CONF), \
             mock.patch('myapp.utils.billing.lago.requests.request',
                        return_value=_resp({'error': 'unauthorized'}, status=401)):
            with self.assertRaises(MyappException):
                lago.ensure_customer(USER)


class CustomerWalletTest(LagoClientBase):

    def test_ensure_customer_creates_when_missing(self):
        calls = self._patch([
            _resp({'error': 'Not Found'}, status=404),
            _resp({'customer': {'external_id': 'cs-user-7', 'currency': 'CNY'}}, status=200),
        ])
        with mock.patch.dict(conf, CONF):
            customer = lago.ensure_customer(USER)
        self.assertEqual(customer['external_id'], 'cs-user-7')
        self.assertEqual(calls[0]['method'], 'GET')
        self.assertEqual(calls[0]['url'], 'http://lago-api.lago.svc:3000/api/v1/customers/cs-user-7')
        self.assertEqual(calls[1]['method'], 'POST')
        self.assertEqual(calls[1]['url'], 'http://lago-api.lago.svc:3000/api/v1/customers')
        self.assertEqual(calls[1]['headers']['Authorization'], 'Bearer lago-key')
        body = json.loads(calls[1]['data'])
        self.assertEqual(body['customer']['external_id'], 'cs-user-7')
        self.assertEqual(body['customer']['email'], 'alice@example.com')
        self.assertEqual(body['customer']['currency'], 'CNY')

    def test_ensure_customer_returns_existing(self):
        calls = self._patch([_resp({'customer': {'external_id': 'cs-user-7'}})])
        with mock.patch.dict(conf, CONF):
            customer = lago.ensure_customer(USER)
        self.assertEqual(customer['external_id'], 'cs-user-7')
        self.assertEqual(len(calls), 1)

    def test_ensure_wallet_creates_when_missing(self):
        calls = self._patch([
            _resp({'wallets': []}),
            _resp({'wallet': {'lago_id': 'w1', 'status': 'active', 'currency': 'CNY', 'balance_cents': 0}}),
        ])
        with mock.patch.dict(conf, CONF):
            wallet = lago.ensure_wallet(USER)
        self.assertEqual(wallet['lago_id'], 'w1')
        self.assertEqual(calls[0]['url'], 'http://lago-api.lago.svc:3000/api/v1/wallets')
        self.assertEqual(calls[0]['params'], {'external_customer_id': 'cs-user-7'})
        body = json.loads(calls[1]['data'])
        self.assertEqual(body['wallet']['external_customer_id'], 'cs-user-7')
        self.assertEqual(body['wallet']['rate_amount'], '1')
        self.assertEqual(body['wallet']['currency'], 'CNY')

    def test_ensure_wallet_reuses_active_wallet(self):
        calls = self._patch([_resp({'wallets': [
            {'lago_id': 'w-old', 'status': 'terminated', 'currency': 'CNY'},
            {'lago_id': 'w1', 'status': 'active', 'currency': 'CNY', 'balance_cents': 100},
        ]})])
        with mock.patch.dict(conf, CONF):
            wallet = lago.ensure_wallet(USER)
        self.assertEqual(wallet['lago_id'], 'w1')
        self.assertEqual(len(calls), 1)

    def test_wallet_balance(self):
        self._patch([_resp({'wallets': [{'lago_id': 'w1', 'status': 'active', 'currency': 'CNY',
                                         'balance_cents': 12345}]})])
        with mock.patch.dict(conf, CONF):
            self.assertEqual(lago.wallet_balance(USER), 123.45)


class WalletTransactionTest(LagoClientBase):

    def test_topup_wallet(self):
        calls = self._patch([
            _resp({'wallets': [{'lago_id': 'w1', 'status': 'active', 'currency': 'CNY'}]}),
            _resp({'wallet_transactions': [{'lago_id': 't1', 'status': 'settled'}]}),
        ])
        with mock.patch.dict(conf, CONF):
            txns = lago.topup_wallet(USER, 20, reference='RC123')
        self.assertEqual(txns[0]['lago_id'], 't1')
        self.assertEqual(calls[1]['url'], 'http://lago-api.lago.svc:3000/api/v1/wallet_transactions')
        body = json.loads(calls[1]['data'])['wallet_transaction']
        self.assertEqual(body['wallet_id'], 'w1')
        self.assertEqual(body['paid_credits'], '20.0')
        self.assertEqual(body['granted_credits'], '0')
        self.assertFalse(body['invoice_requires_successful_payment'])
        self.assertEqual(body['metadata'], [{'key': 'order_id', 'value': 'RC123'}])

    def test_topup_rejects_non_positive(self):
        with mock.patch.dict(conf, CONF):
            with self.assertRaises(MyappException):
                lago.topup_wallet(USER, 0)

    def test_void_credits(self):
        calls = self._patch([
            _resp({'wallets': [{'lago_id': 'w1', 'status': 'active', 'currency': 'CNY'}]}),
            _resp({'wallet_transactions': [{'lago_id': 't2'}]}),
        ])
        with mock.patch.dict(conf, CONF):
            txns = lago.void_credits(USER, 5, reference='DB1')
        self.assertEqual(txns[0]['lago_id'], 't2')
        body = json.loads(calls[1]['data'])['wallet_transaction']
        self.assertEqual(body['wallet_id'], 'w1')
        self.assertEqual(body['voided_credits'], '5.0')
        self.assertEqual(body['metadata'], [{'key': 'bill_id', 'value': 'DB1'}])

    def test_void_rejects_non_positive(self):
        with mock.patch.dict(conf, CONF):
            with self.assertRaises(MyappException):
                lago.void_credits(USER, -1)


class InvoiceTest(LagoClientBase):

    def test_create_invoice(self):
        calls = self._patch([_resp({'invoice': {'lago_id': 'inv-1', 'number': 'LAGO-INV-1'}})])
        with mock.patch.dict(conf, CONF):
            invoice = lago.create_invoice(USER, '技术服务费', 12300)
        self.assertEqual(invoice['lago_id'], 'inv-1')
        self.assertEqual(calls[0]['url'], 'http://lago-api.lago.svc:3000/api/v1/invoices')
        body = json.loads(calls[0]['data'])['invoice']
        self.assertEqual(body['external_customer_id'], 'cs-user-7')
        self.assertEqual(body['currency'], 'CNY')
        fee = body['fees'][0]
        self.assertEqual(fee['description'], '技术服务费')
        self.assertEqual(fee['unit_amount_cents'], 12300)
        self.assertEqual(fee['units'], '1')

    def test_list_invoices(self):
        calls = self._patch([_resp({'invoices': [{'lago_id': 'inv-1'}]})])
        with mock.patch.dict(conf, CONF):
            invoices = lago.list_invoices(USER)
        self.assertEqual(invoices[0]['lago_id'], 'inv-1')
        self.assertEqual(calls[0]['params']['external_customer_id'], 'cs-user-7')

    def test_list_all_invoices_for_admin(self):
        calls = self._patch([_resp({'invoices': []})])
        with mock.patch.dict(conf, CONF):
            lago.list_invoices(None)
        self.assertNotIn('external_customer_id', calls[0]['params'])


if __name__ == '__main__':
    unittest.main()
