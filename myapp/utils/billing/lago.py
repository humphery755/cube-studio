"""Lago（开源计量计费平台，API v1）客户端：客户 / 预付钱包 / 钱包交易 / 发票。

职责边界：
- 发票：Lago 为唯一真源（发票申请审批通过后由 platform 调 create_invoice 在 Lago 开具）
- 钱包：配置 LAGO_API_URL/LAGO_API_KEY 后，充值入账与余额支付镜像记入 Lago 钱包流水用于对账；
  平台预付余额真源保留本地账本（MyUser.balance，见 myapp/utils/billing/__init__.py 说明）
配置：LAGO_API_URL / LAGO_API_KEY / BILLING_CURRENCY（默认 CNY）；未配置显式报错，不静默降级。
"""
import json

import requests

from myapp.exceptions import MyappException
from myapp.utils.billing import conf_value

TIMEOUT = 15


def lago_enabled():
    """Lago 是否已配置（发票开具必配；钱包同步按此开关）。"""
    return bool(conf_value('LAGO_API_URL') and conf_value('LAGO_API_KEY'))


def require_lago():
    """返回 (base_url, headers)；未配置显式报错。"""
    url = conf_value('LAGO_API_URL')
    key = conf_value('LAGO_API_KEY')
    if not url or not key:
        raise MyappException('未配置 LAGO_API_URL / LAGO_API_KEY，请先部署 Lago（见 install/kubernetes/lago/README.md）')
    return url.rstrip('/'), {'Authorization': 'Bearer %s' % key, 'Content-Type': 'application/json'}


def currency():
    return conf_value('BILLING_CURRENCY') or 'CNY'


def _request(method, path, payload=None, params=None, allow_404=False):
    base, headers = require_lago()
    url = base + '/api/v1' + path
    try:
        resp = requests.request(
            method, url, params=params, headers=headers, timeout=TIMEOUT,
            data=json.dumps(payload, ensure_ascii=False) if payload is not None else None)
    except requests.RequestException as e:
        raise MyappException('Lago 不可达：%s' % e)
    if allow_404 and resp.status_code == 404:
        return None
    if not 200 <= resp.status_code < 300:
        raise MyappException('Lago 请求失败（%s %s HTTP %s）：%s' % (method, path, resp.status_code, resp.text[:300]))
    return resp.json()


def customer_external_id(user):
    """平台用户 → Lago customer external_id。"""
    return 'cs-user-%s' % user.id


def ensure_customer(user):
    """确保 Lago 客户存在（不存在则创建），返回 customer dict。"""
    external_id = customer_external_id(user)
    customer = _request('GET', '/customers/%s' % external_id, allow_404=True)
    if customer:
        return customer.get('customer', customer)
    created = _request('POST', '/customers', {
        'customer': {
            'external_id': external_id,
            'name': getattr(user, 'nickname', '') or user.username,
            'email': getattr(user, 'email', '') or '',
            'currency': currency(),
        }
    })
    return created.get('customer', created)


def ensure_wallet(user):
    """取用户活跃预付钱包（无则创建，1 信用点=1 元），返回 wallet dict。"""
    external_id = customer_external_id(user)
    payload = _request('GET', '/wallets', params={'external_customer_id': external_id})
    for wallet in payload.get('wallets') or []:
        if wallet.get('status') == 'active' and wallet.get('currency') == currency():
            return wallet
    created = _request('POST', '/wallets', {'wallet': {
        'external_customer_id': external_id,
        'rate_amount': '1',
        'currency': currency(),
        'name': 'prepaid',
    }})
    return created.get('wallet', created)


def wallet_balance(user):
    """用户可用余额（元）：Lago 钱包 balance_cents / 100。"""
    wallet = ensure_wallet(user)
    return round(float(wallet.get('balance_cents', 0) or 0) / 100.0, 2)


def topup_wallet(user, amount, reference=''):
    """充值入账到 Lago 钱包：POST /wallet_transactions paid_credits（metadata.order_id 对账）。"""
    amount = round(float(amount), 2)
    if amount <= 0:
        raise MyappException('入账金额必须大于 0')
    wallet = ensure_wallet(user)
    metadata = [{'key': 'order_id', 'value': str(reference)}] if reference else []
    payload = _request('POST', '/wallet_transactions', {'wallet_transaction': {
        'wallet_id': wallet.get('lago_id'),
        'paid_credits': str(amount),
        'granted_credits': '0',
        'invoice_requires_successful_payment': False,
        'name': 'recharge %s' % (reference or ''),
        'metadata': metadata,
    }})
    return payload.get('wallet_transactions') or []


def void_credits(user, amount, reference=''):
    """扣减 Lago 钱包余额（余额支付账单镜像）：POST /wallet_transactions voided_credits。"""
    amount = round(float(amount), 2)
    if amount <= 0:
        raise MyappException('扣减金额必须大于 0')
    wallet = ensure_wallet(user)
    metadata = [{'key': 'bill_id', 'value': str(reference)}] if reference else []
    payload = _request('POST', '/wallet_transactions', {'wallet_transaction': {
        'wallet_id': wallet.get('lago_id'),
        'voided_credits': str(amount),
        'metadata': metadata,
    }})
    return payload.get('wallet_transactions') or []


def create_invoice(user, description, amount_cents, units='1', add_on_code=None):
    """开具一次性发票（发票审批通过后调用）：POST /invoices。返回 Lago invoice dict。"""
    fee = {
        'invoice_display_name': description,
        'description': description,
        'units': str(units),
        'unit_amount_cents': int(amount_cents),
    }
    if add_on_code:
        fee['add_on_code'] = add_on_code
    payload = _request('POST', '/invoices', {'invoice': {
        'external_customer_id': customer_external_id(user),
        'currency': currency(),
        'fees': [fee],
    }})
    return payload.get('invoice', payload)


def list_invoices(user=None, per_page=20, page=1):
    """查询发票列表（Lago 发票真源）：GET /invoices。"""
    params = {'per_page': per_page, 'page': page}
    if user is not None:
        params['external_customer_id'] = customer_external_id(user)
    payload = _request('GET', '/invoices', params=params)
    return payload.get('invoices') or []
