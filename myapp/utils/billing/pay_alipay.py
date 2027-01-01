"""支付宝渠道适配（官方 alipay-sdk-python）：不自写签名与 HTTP 细节。

配置（config.py / 环境变量）：
- ALIPAY_APP_ID / ALIPAY_PRIVATE_KEY_PATH / ALIPAY_PUBLIC_KEY_PATH / ALIPAY_NOTIFY_URL
- 可选 ALIPAY_GATEWAY（默认 https://openapi.alipay.com/gateway.do，沙箱可覆盖）
未配置或 SDK 未安装显式报错（不静默降级）。
"""
import json
import logging

from myapp.exceptions import MyappException
from myapp.utils.billing import conf_value

REQUIRED_KEYS = ('ALIPAY_APP_ID', 'ALIPAY_PRIVATE_KEY_PATH', 'ALIPAY_PUBLIC_KEY_PATH', 'ALIPAY_NOTIFY_URL')
DEFAULT_GATEWAY = 'https://openapi.alipay.com/gateway.do'


def _sdk():
    try:
        from alipay.aop.api.AlipayClientConfig import AlipayClientConfig
        from alipay.aop.api.DefaultAlipayClient import DefaultAlipayClient
        from alipay.aop.api.request.AlipayTradePrecreateRequest import AlipayTradePrecreateRequest
        from alipay.aop.api.domain.AlipayTradePrecreateModel import AlipayTradePrecreateModel
        from alipay.aop.api.util.SignatureUtils import verify_with_rsa
    except ImportError as e:
        raise MyappException('未安装 alipay-sdk-python，请 pip install alipay-sdk-python：%s' % e)
    return AlipayClientConfig, DefaultAlipayClient, AlipayTradePrecreateRequest, AlipayTradePrecreateModel, verify_with_rsa


def require_config():
    values = {key: conf_value(key) for key in REQUIRED_KEYS}
    missing = [key for key, value in values.items() if not value]
    if missing:
        raise MyappException('支付宝未配置：缺少 %s' % ', '.join(missing))
    return values


def _read_key(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def create_precreate(order_id, amount, subject):
    """统一收单交易预创建（当面付扫码），返回 {'qr_code': ...}。"""
    cfg = require_config()
    AlipayClientConfig, DefaultAlipayClient, PrecreateRequest, PrecreateModel, _verify = _sdk()
    config = AlipayClientConfig()
    config.server_url = conf_value('ALIPAY_GATEWAY') or DEFAULT_GATEWAY
    config.app_id = cfg['ALIPAY_APP_ID']
    config.app_private_key = _read_key(cfg['ALIPAY_PRIVATE_KEY_PATH'])
    config.alipay_public_key = _read_key(cfg['ALIPAY_PUBLIC_KEY_PATH'])
    config.sign_type = 'RSA2'
    client = DefaultAlipayClient(alipay_client_config=config, logger=logging.getLogger('myapp.billing.alipay'))
    model = PrecreateModel()
    model.out_trade_no = order_id
    model.total_amount = '%.2f' % float(amount)
    model.subject = subject
    request = PrecreateRequest(biz_model=model)
    request.notify_url = cfg['ALIPAY_NOTIFY_URL']
    content = client.execute(request)
    parsed = json.loads(content)
    body = parsed.get('alipay_trade_precreate_response') or {}
    if body.get('code') != '10000':
        raise MyappException('支付宝预下单失败：%s' % (body.get('sub_msg') or body.get('msg') or content))
    qr_code = body.get('qr_code', '')
    if not qr_code:
        raise MyappException('支付宝预下单返回缺少 qr_code：%s' % content)
    return {'qr_code': qr_code}


def parse_notify(params):
    """异步通知验签（SignatureUtils.verify_with_rsa）。返回 {'order_id','amount','paid'}。"""
    cfg = require_config()
    _config_cls, _client_cls, _request_cls, _model_cls, verify_with_rsa = _sdk()
    alipay_public_key = _read_key(cfg['ALIPAY_PUBLIC_KEY_PATH'])
    data = dict(params or {})
    sign = data.pop('sign', '')
    sign_type = data.pop('sign_type', 'RSA2')
    if not sign:
        raise MyappException('支付宝回调缺少 sign')
    content = '&'.join('%s=%s' % (key, data[key]) for key in sorted(data) if data[key] not in (None, ''))
    if not verify_with_rsa(alipay_public_key, content, sign, sign_type=sign_type, charset='utf-8'):
        raise MyappException('支付宝回调验签失败')
    return {
        'order_id': data.get('out_trade_no', ''),
        'amount': round(float(data.get('total_amount', 0) or 0), 2),
        'paid': data.get('trade_status') in ('TRADE_SUCCESS', 'TRADE_FINISHED'),
    }
