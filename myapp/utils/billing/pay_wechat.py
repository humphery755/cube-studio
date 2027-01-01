"""微信支付渠道适配（wechatpayv3 SDK）：不自写签名与 HTTP 细节。

配置（config.py / 环境变量）：
- WECHATPAY_MCHID / WECHATPAY_APPID / WECHATPAY_CERT_SERIAL_NO / WECHATPAY_APIV3_KEY
- WECHATPAY_PRIVATE_KEY_PATH（商户私钥 apiclient_key.pem 路径）
- WECHATPAY_NOTIFY_URL（异步回调地址）
- 可选 WECHATPAY_CERT_DIR（平台证书缓存目录）
未配置或 SDK 未安装显式报错（不静默降级）。
"""
import json

from myapp.exceptions import MyappException
from myapp.utils.billing import conf_value

REQUIRED_KEYS = ('WECHATPAY_MCHID', 'WECHATPAY_APPID', 'WECHATPAY_CERT_SERIAL_NO',
                 'WECHATPAY_APIV3_KEY', 'WECHATPAY_PRIVATE_KEY_PATH', 'WECHATPAY_NOTIFY_URL')


def _sdk():
    try:
        from wechatpayv3 import WeChatPay, WeChatPayType
    except ImportError as e:
        raise MyappException('未安装 wechatpayv3 SDK，请 pip install wechatpayv3：%s' % e)
    return WeChatPay, WeChatPayType


def require_config():
    values = {key: conf_value(key) for key in REQUIRED_KEYS}
    missing = [key for key, value in values.items() if not value]
    if missing:
        raise MyappException('微信支付未配置：缺少 %s' % ', '.join(missing))
    return values


def _client():
    WeChatPay, WeChatPayType = _sdk()
    cfg = require_config()
    with open(cfg['WECHATPAY_PRIVATE_KEY_PATH'], encoding='utf-8') as f:
        private_key = f.read()
    kwargs = {
        'wechatpay_type': WeChatPayType.NATIVE,
        'mchid': cfg['WECHATPAY_MCHID'],
        'private_key': private_key,
        'cert_serial_no': cfg['WECHATPAY_CERT_SERIAL_NO'],
        'apiv3_key': cfg['WECHATPAY_APIV3_KEY'],
        'appid': cfg['WECHATPAY_APPID'],
        'notify_url': cfg['WECHATPAY_NOTIFY_URL'],
    }
    cert_dir = conf_value('WECHATPAY_CERT_DIR')
    if cert_dir:
        kwargs['cert_dir'] = cert_dir
    return WeChatPay(**kwargs), WeChatPayType


def create_native_pay(order_id, amount, description):
    """统一下单（Native 扫码），返回 {'code_url': ...}；金额入参单位元，SDK 按分下单。"""
    client, WeChatPayType = _client()
    total_cents = int(round(float(amount) * 100))
    code, message = client.pay(description=description, out_trade_no=order_id,
                               amount={'total': total_cents}, pay_type=WeChatPayType.NATIVE)
    if code != 200:
        raise MyappException('微信支付下单失败（%s）：%s' % (code, message))
    data = json.loads(message) if isinstance(message, str) else message
    code_url = (data or {}).get('code_url', '')
    if not code_url:
        raise MyappException('微信支付下单返回缺少 code_url：%s' % message)
    return {'code_url': code_url}


def parse_notify(headers, body):
    """回调验签+解密（wechatpayv3 callback 完成验签与 AES-GCM 解密）。返回 {'order_id','amount','paid'}。"""
    client, _ = _client()
    result = client.callback(headers, body)
    if not result:
        raise MyappException('微信支付回调验签失败')
    resource = result.get('resource') or {}
    amount = resource.get('amount') or {}
    return {
        'order_id': resource.get('out_trade_no', ''),
        'amount': round(float(amount.get('total', 0) or 0) / 100.0, 2),
        'paid': resource.get('trade_state') == 'SUCCESS',
    }
