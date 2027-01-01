"""WP-B1 支付渠道适配（wechatpayv3 / alipay-sdk-python）：mock SDK 单测，校验调用参数与错误处理。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_billing_payment_channels.py'
"""
import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.exceptions import MyappException
from myapp.utils.billing import pay_alipay, pay_wechat


class _FakeWeChatPayType:
    NATIVE = 'NATIVE'


class _FakeWeChatPay:
    instances = []
    pay_result = (200, json.dumps({'code_url': 'weixin://wxpay/bizpayurl?pr=abc'}))
    callback_result = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.pay_kwargs = None
        self.callback_args = None
        _FakeWeChatPay.instances.append(self)

    def pay(self, **kwargs):
        self.pay_kwargs = kwargs
        return _FakeWeChatPay.pay_result

    def callback(self, headers, body):
        self.callback_args = (headers, body)
        return _FakeWeChatPay.callback_result


def _wechat_modules():
    module = types.ModuleType('wechatpayv3')
    module.WeChatPay = _FakeWeChatPay
    module.WeChatPayType = _FakeWeChatPayType
    return {'wechatpayv3': module}


class WechatAdapterTest(unittest.TestCase):

    def setUp(self):
        _FakeWeChatPay.instances = []
        _FakeWeChatPay.pay_result = (200, json.dumps({'code_url': 'weixin://wxpay/bizpayurl?pr=abc'}))
        _FakeWeChatPay.callback_result = None
        self.key_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.tmp_wechat_key.pem')
        with open(self.key_path, 'w', encoding='utf-8') as f:
            f.write('PRIVATE-KEY')
        self.addCleanup(lambda: os.path.exists(self.key_path) and os.remove(self.key_path))
        self.conf = {
            'WECHATPAY_MCHID': '1900009191', 'WECHATPAY_APPID': 'wx111',
            'WECHATPAY_CERT_SERIAL_NO': 'SERIAL1', 'WECHATPAY_APIV3_KEY': 'apiv3key',
            'WECHATPAY_PRIVATE_KEY_PATH': self.key_path,
            'WECHATPAY_NOTIFY_URL': 'https://example.com/recharge_modelview/api/notify/wechat',
        }

    def test_missing_config_raises(self):
        with mock.patch.dict(conf, {'WECHATPAY_MCHID': ''}), \
             mock.patch.dict(sys.modules, _wechat_modules()):
            with self.assertRaises(MyappException) as ctx:
                pay_wechat.create_native_pay('RC1', 10, '充值')
        self.assertIn('未配置', str(ctx.exception))

    def test_missing_sdk_raises(self):
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, {'wechatpayv3': None}):
            with self.assertRaises(MyappException) as ctx:
                pay_wechat.create_native_pay('RC1', 10, '充值')
        self.assertIn('wechatpayv3', str(ctx.exception))

    def test_create_native_pay(self):
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, _wechat_modules()):
            result = pay_wechat.create_native_pay('RC123', 50.5, '账户充值 RC123')
        self.assertEqual(result, {'code_url': 'weixin://wxpay/bizpayurl?pr=abc'})
        client = _FakeWeChatPay.instances[0]
        self.assertEqual(client.kwargs['mchid'], '1900009191')
        self.assertEqual(client.kwargs['appid'], 'wx111')
        self.assertEqual(client.kwargs['private_key'], 'PRIVATE-KEY')
        self.assertEqual(client.kwargs['cert_serial_no'], 'SERIAL1')
        self.assertEqual(client.kwargs['apiv3_key'], 'apiv3key')
        self.assertEqual(client.pay_kwargs['out_trade_no'], 'RC123')
        self.assertEqual(client.pay_kwargs['amount'], {'total': 5050})
        self.assertEqual(client.pay_kwargs['pay_type'], 'NATIVE')

    def test_create_native_pay_error_code_raises(self):
        _FakeWeChatPay.pay_result = (400, '{"message": "bad"}')
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, _wechat_modules()):
            with self.assertRaises(MyappException):
                pay_wechat.create_native_pay('RC1', 10, '充值')

    def test_create_native_pay_without_code_url_raises(self):
        _FakeWeChatPay.pay_result = (200, json.dumps({'prepay_id': 'x'}))
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, _wechat_modules()):
            with self.assertRaises(MyappException):
                pay_wechat.create_native_pay('RC1', 10, '充值')

    def test_parse_notify_success(self):
        _FakeWeChatPay.callback_result = {'event_type': 'TRANSACTION.SUCCESS', 'resource': {
            'out_trade_no': 'RC123', 'trade_state': 'SUCCESS', 'amount': {'total': 5050}}}
        headers = {'Wechatpay-Signature': 'sig'}
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, _wechat_modules()):
            notice = pay_wechat.parse_notify(headers, '{"raw": true}')
        self.assertEqual(notice, {'order_id': 'RC123', 'amount': 50.5, 'paid': True})
        self.assertEqual(_FakeWeChatPay.instances[0].callback_args, (headers, '{"raw": true}'))

    def test_parse_notify_failed_verification_raises(self):
        _FakeWeChatPay.callback_result = None
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, _wechat_modules()):
            with self.assertRaises(MyappException):
                pay_wechat.parse_notify({}, '{}')

    def test_parse_notify_unpaid(self):
        _FakeWeChatPay.callback_result = {'resource': {'out_trade_no': 'RC123', 'trade_state': 'NOTPAY',
                                                       'amount': {'total': 100}}}
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, _wechat_modules()):
            notice = pay_wechat.parse_notify({}, '{}')
        self.assertFalse(notice['paid'])


class _FakeAlipayConfig:
    def __init__(self):
        self.server_url = ''
        self.app_id = ''
        self.app_private_key = ''
        self.alipay_public_key = ''
        self.sign_type = ''
        self.charset = 'utf-8'


class _FakePrecreateModel:
    def __init__(self):
        self.out_trade_no = ''
        self.total_amount = ''
        self.subject = ''


class _FakePrecreateRequest:
    def __init__(self, biz_model=None):
        self.biz_model = biz_model
        self.notify_url = ''


class _FakeDefaultAlipayClient:
    instances = []
    response = {'alipay_trade_precreate_response': {'code': '10000', 'qr_code': 'https://qr.alipay.com/abc'}}

    def __init__(self, alipay_client_config=None, logger=None):
        self.config = alipay_client_config
        self.request = None
        _FakeDefaultAlipayClient.instances.append(self)

    def execute(self, request):
        self.request = request
        return json.dumps(_FakeDefaultAlipayClient.response)


def _alipay_modules(verify_fn):
    names = {
        'alipay': types.ModuleType('alipay'),
        'alipay.aop': types.ModuleType('alipay.aop'),
        'alipay.aop.api': types.ModuleType('alipay.aop.api'),
        'alipay.aop.api.AlipayClientConfig': types.ModuleType('alipay.aop.api.AlipayClientConfig'),
        'alipay.aop.api.DefaultAlipayClient': types.ModuleType('alipay.aop.api.DefaultAlipayClient'),
        'alipay.aop.api.request': types.ModuleType('alipay.aop.api.request'),
        'alipay.aop.api.request.AlipayTradePrecreateRequest': types.ModuleType('alipay.aop.api.request.AlipayTradePrecreateRequest'),
        'alipay.aop.api.domain': types.ModuleType('alipay.aop.api.domain'),
        'alipay.aop.api.domain.AlipayTradePrecreateModel': types.ModuleType('alipay.aop.api.domain.AlipayTradePrecreateModel'),
        'alipay.aop.api.util': types.ModuleType('alipay.aop.api.util'),
        'alipay.aop.api.util.SignatureUtils': types.ModuleType('alipay.aop.api.util.SignatureUtils'),
    }
    names['alipay.aop.api.AlipayClientConfig'].AlipayClientConfig = _FakeAlipayConfig
    names['alipay.aop.api.DefaultAlipayClient'].DefaultAlipayClient = _FakeDefaultAlipayClient
    names['alipay.aop.api.request.AlipayTradePrecreateRequest'].AlipayTradePrecreateRequest = _FakePrecreateRequest
    names['alipay.aop.api.domain.AlipayTradePrecreateModel'].AlipayTradePrecreateModel = _FakePrecreateModel
    names['alipay.aop.api.util.SignatureUtils'].verify_with_rsa = verify_fn
    return names


class AlipayAdapterTest(unittest.TestCase):

    def setUp(self):
        _FakeDefaultAlipayClient.instances = []
        _FakeDefaultAlipayClient.response = {'alipay_trade_precreate_response': {
            'code': '10000', 'qr_code': 'https://qr.alipay.com/abc'}}
        here = os.path.dirname(os.path.abspath(__file__))
        self.priv_path = os.path.join(here, '.tmp_alipay_priv.pem')
        self.pub_path = os.path.join(here, '.tmp_alipay_pub.pem')
        with open(self.priv_path, 'w', encoding='utf-8') as f:
            f.write('APP-PRIVATE-KEY')
        with open(self.pub_path, 'w', encoding='utf-8') as f:
            f.write('ALIPAY-PUBLIC-KEY')
        self.addCleanup(lambda: [os.remove(p) for p in (self.priv_path, self.pub_path) if os.path.exists(p)])
        self.conf = {
            'ALIPAY_APP_ID': '2021000001', 'ALIPAY_PRIVATE_KEY_PATH': self.priv_path,
            'ALIPAY_PUBLIC_KEY_PATH': self.pub_path,
            'ALIPAY_NOTIFY_URL': 'https://example.com/recharge_modelview/api/notify/alipay',
            'ALIPAY_GATEWAY': '',
        }

    def test_missing_config_raises(self):
        with mock.patch.dict(conf, {'ALIPAY_APP_ID': ''}), \
             mock.patch.dict(sys.modules, _alipay_modules(lambda *a, **k: True)):
            with self.assertRaises(MyappException):
                pay_alipay.create_precreate('RC1', 10, '充值')

    def test_missing_sdk_raises(self):
        with mock.patch.dict(conf, self.conf), mock.patch.dict(sys.modules, {'alipay': None}):
            with self.assertRaises(MyappException) as ctx:
                pay_alipay.create_precreate('RC1', 10, '充值')
        self.assertIn('alipay-sdk-python', str(ctx.exception))

    def test_create_precreate(self):
        with mock.patch.dict(conf, self.conf), \
             mock.patch.dict(sys.modules, _alipay_modules(lambda *a, **k: True)):
            result = pay_alipay.create_precreate('RC123', 12.3, '账户充值 RC123')
        self.assertEqual(result, {'qr_code': 'https://qr.alipay.com/abc'})
        client = _FakeDefaultAlipayClient.instances[0]
        self.assertEqual(client.config.server_url, pay_alipay.DEFAULT_GATEWAY)
        self.assertEqual(client.config.app_id, '2021000001')
        self.assertEqual(client.config.app_private_key, 'APP-PRIVATE-KEY')
        self.assertEqual(client.config.alipay_public_key, 'ALIPAY-PUBLIC-KEY')
        self.assertEqual(client.config.sign_type, 'RSA2')
        model = client.request.biz_model
        self.assertEqual(model.out_trade_no, 'RC123')
        self.assertEqual(model.total_amount, '12.30')
        self.assertEqual(client.request.notify_url, self.conf['ALIPAY_NOTIFY_URL'])

    def test_create_precreate_error_raises(self):
        _FakeDefaultAlipayClient.response = {'alipay_trade_precreate_response': {
            'code': '40004', 'sub_msg': '业务处理失败'}}
        with mock.patch.dict(conf, self.conf), \
             mock.patch.dict(sys.modules, _alipay_modules(lambda *a, **k: True)):
            with self.assertRaises(MyappException):
                pay_alipay.create_precreate('RC1', 10, '充值')

    def test_parse_notify_success(self):
        captured = {}

        def fake_verify(public_key, content, sign, sign_type='RSA2', charset='utf-8'):
            captured.update(public_key=public_key, content=content, sign=sign,
                            sign_type=sign_type, charset=charset)
            return True

        params = {'out_trade_no': 'RC123', 'total_amount': '12.30', 'trade_status': 'TRADE_SUCCESS',
                  'sign': 'SIG', 'sign_type': 'RSA2', 'app_id': '2021000001'}
        with mock.patch.dict(conf, self.conf), \
             mock.patch.dict(sys.modules, _alipay_modules(fake_verify)):
            notice = pay_alipay.parse_notify(params)
        self.assertEqual(notice, {'order_id': 'RC123', 'amount': 12.3, 'paid': True})
        self.assertEqual(captured['public_key'], 'ALIPAY-PUBLIC-KEY')
        self.assertEqual(captured['sign'], 'SIG')
        self.assertEqual(captured['content'],
                         'app_id=2021000001&out_trade_no=RC123&total_amount=12.30&trade_status=TRADE_SUCCESS')

    def test_parse_notify_bad_signature_raises(self):
        with mock.patch.dict(conf, self.conf), \
             mock.patch.dict(sys.modules, _alipay_modules(lambda *a, **k: False)):
            with self.assertRaises(MyappException):
                pay_alipay.parse_notify({'out_trade_no': 'RC1', 'total_amount': '1',
                                         'trade_status': 'TRADE_SUCCESS', 'sign': 'SIG'})

    def test_parse_notify_missing_sign_raises(self):
        with mock.patch.dict(conf, self.conf), \
             mock.patch.dict(sys.modules, _alipay_modules(lambda *a, **k: True)):
            with self.assertRaises(MyappException):
                pay_alipay.parse_notify({'out_trade_no': 'RC1'})

    def test_parse_notify_unpaid(self):
        params = {'out_trade_no': 'RC1', 'total_amount': '1', 'trade_status': 'WAIT_BUYER_PAY', 'sign': 'SIG'}
        with mock.patch.dict(conf, self.conf), \
             mock.patch.dict(sys.modules, _alipay_modules(lambda *a, **k: True)):
            notice = pay_alipay.parse_notify(params)
        self.assertFalse(notice['paid'])


if __name__ == '__main__':
    unittest.main()
