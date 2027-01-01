"""账户充值：本地订单（bill 表，订单与幂等记录）+ 支付渠道 SDK 适配 + 幂等入账。

- 订单号：RC + 时间戳(yyyymmddHHMMSS) + 6 位随机
- 渠道：wechat（wechatpayv3）/ alipay（alipay-sdk-python）/ offline（对公汇款，管理员确认到账）
- 入账唯一出口 settle_order(bill_id)：账单行 with_for_update 判状态 + 本地账本加余额
  （user.add_balance 内部锁用户行）；配置 Lago 时同步镜像 Lago 钱包 top-up（metadata.order_id=订单号）。
重复回调/重复确认不重复入账。
"""
import datetime
import json
import random

from myapp import conf, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.security import MyUser
from myapp.utils.billing import conf_value, lago, pay_alipay, pay_wechat

BILL_TYPE = 'recharge'
CHANNELS = ('wechat', 'alipay', 'offline')
GATEWAY_CHANNELS = ('wechat', 'alipay')
UNPAID_STATUS = 'unpaid'
PAID_STATUS = 'paid'
TIME_FORMAT = '%Y-%m-%d %H:%M:%S'


def generate_order_id(now=None):
    """充值订单号：RC + 时间戳(yyyymmddHHMMSS) + 6 位随机数。"""
    now = now or datetime.datetime.now()
    return 'RC%s%06d' % (now.strftime('%Y%m%d%H%M%S'), random.randint(0, 999999))


def remark_code(user):
    """对公汇款识别码 = 前缀 + 用户名 + 用户 id（汇款备注用于识别到账用户）。"""
    prefix = conf_value('OFFLINE_PAYMENT_PREFIX') or 'CS'
    return '%s%s%s' % (prefix, user.username, user.id)


def bank_account():
    """对公汇款账户配置；未配置显式报错（不静默返回空账户）。"""
    account = conf.get('OFFLINE_PAYMENT_ACCOUNT')
    if not isinstance(account, dict) or not (account.get('account_name') or account.get('account_no')):
        raise MyappException('对公汇款账户未配置（OFFLINE_PAYMENT_ACCOUNT），暂不可发起对公汇款')
    return account


def account_info(user):
    """账户信息：余额（本地账本真源）、汇款识别码、对公账户、Lago 同步开关。"""
    account = conf.get('OFFLINE_PAYMENT_ACCOUNT')
    account = account if isinstance(account, dict) else {}
    return {
        'balance': user.get_balance(),
        'remark_code': remark_code(user),
        'bank_account': account,
        'bank_account_configured': bool(account.get('account_no')),
        'lago_enabled': lago.lago_enabled(),
    }


def create_order(user, amount, channel='wechat', now=None):
    """创建充值订单，返回 (bill, pay_info)。下单失败不落订单（快速失败）。"""
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise MyappException('充值金额格式错误：%s' % amount)
    if amount <= 0:
        raise MyappException('充值金额必须大于 0')
    if channel not in CHANNELS:
        raise MyappException('不支持的充值渠道：%s（可选 %s）' % (channel, '/'.join(CHANNELS)))
    now = now or datetime.datetime.now()
    order_id = generate_order_id(now)
    if channel == 'offline':
        pay_info = {
            'channel': 'offline',
            'remark_code': remark_code(user),
            'bank_account': bank_account(),
            'message': '请按汇款识别码备注汇款，管理员确认到账后余额入账',
        }
    elif channel == 'wechat':
        created = pay_wechat.create_native_pay(order_id, amount, '账户充值 %s' % order_id)
        pay_info = {'channel': 'wechat', 'code_url': created['code_url'], 'qr_code': '',
                    'message': '请使用微信扫码支付，支付成功后自动入账'}
    else:
        created = pay_alipay.create_precreate(order_id, amount, '账户充值 %s' % order_id)
        pay_info = {'channel': 'alipay', 'code_url': '', 'qr_code': created['qr_code'],
                    'message': '请使用支付宝扫码支付，支付成功后自动入账'}
    bill = Bill(user_id=user.id, bill_id=order_id, status=UNPAID_STATUS,
                date=now.strftime('%Y-%m-%d'), amount=str(amount),
                discount_amount='0', voucher='0', balance_payment='0', details='',
                expand=json.dumps({'bill_type': BILL_TYPE, 'channel': channel, 'pay_info': pay_info},
                                  ensure_ascii=False))
    try:
        db.session.add(bill)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return bill, pay_info


def find_order(order_id, session=None):
    """按订单号查充值订单（expand.bill_type=recharge）。"""
    session = session or db.session
    rows = session.query(Bill).filter(Bill.bill_id == order_id).all()
    for row in rows:
        if row.bill_type == BILL_TYPE:
            return row
    return None


def order_status(order_id):
    """订单状态查询：订单号、状态、金额、渠道、支付信息、入账时间。"""
    bill = find_order(order_id)
    if bill is None:
        raise MyappException('充值订单不存在：%s' % order_id)
    expand = bill.expand_dict
    return {
        'order_id': bill.bill_id,
        'status': bill.status,
        'amount': float(bill.amount or 0),
        'date': bill.date,
        'channel': expand.get('channel', ''),
        'pay_info': expand.get('pay_info', {}),
        'settled_at': expand.get('settled_at', ''),
    }


def settle_order(bill_id):
    """充值订单入账唯一出口（幂等）：账单行锁判状态 + 用户行锁加余额 + Lago 钱包镜像。

    未支付才置已支付并加余额；已支付直接返回（重复回调/重复确认不会重复入账）。
    """
    session = db.session
    try:
        bill = session.query(Bill).filter(Bill.bill_id == bill_id).with_for_update().first()
        if bill is None or bill.bill_type != BILL_TYPE:
            raise MyappException('充值订单不存在：%s' % bill_id)
        order_id = bill.bill_id
        if bill.status == PAID_STATUS:
            user = session.query(MyUser).filter(MyUser.id == bill.user_id).first()
            return {'order_id': order_id, 'status': bill.status, 'settled': False,
                    'amount': float(bill.amount or 0),
                    'balance': user.get_balance() if user else 0.0}
        if bill.status != UNPAID_STATUS:
            raise MyappException('充值订单状态异常，无法入账：%s（%s）' % (bill_id, bill.status))
        user = session.query(MyUser).filter(MyUser.id == bill.user_id).first()
        if user is None:
            raise MyappException('充值订单用户不存在：%s' % bill_id)
        amount = round(float(bill.amount or 0), 2)
        balance = user.add_balance(amount, session=session)
        if lago.lago_enabled():
            lago.topup_wallet(user, amount, reference=order_id)
        bill.status = PAID_STATUS
        expand = bill.expand_dict
        expand['settled_at'] = datetime.datetime.now().strftime(TIME_FORMAT)
        bill.expand = json.dumps(expand, ensure_ascii=False)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {'order_id': order_id, 'status': PAID_STATUS, 'settled': True,
            'amount': amount, 'balance': balance}


def confirm_offline_order(order_id):
    """管理员确认对公汇款到账：仅 offline 渠道订单可确认，入账走 settle_order（幂等）。"""
    bill = find_order(order_id)
    if bill is None:
        raise MyappException('充值订单不存在：%s' % order_id)
    channel = bill.expand_dict.get('channel', '')
    if channel != 'offline':
        raise MyappException('仅对公汇款订单可人工确认到账，该订单渠道为：%s' % channel)
    return settle_order(order_id)


def handle_notify(channel, payload, headers=None):
    """支付渠道异步回调：SDK 验签解密 → 校验订单渠道与金额 → settle_order（幂等）。"""
    if channel not in GATEWAY_CHANNELS:
        raise MyappException('渠道 %s 不支持支付回调（对公汇款由管理员确认到账）' % channel)
    if channel == 'wechat':
        notice = pay_wechat.parse_notify(headers or {}, payload or '')
    else:
        notice = pay_alipay.parse_notify(payload or {})
    order_id = str(notice.get('order_id', '') or '')
    if not order_id:
        raise MyappException('支付回调缺少订单号')
    if not notice.get('paid'):
        return {'order_id': order_id, 'status': 'ignored', 'settled': False,
                'message': '非支付成功回调，不入账'}
    bill = find_order(order_id)
    if bill is None:
        raise MyappException('充值订单不存在：%s' % order_id)
    channel_in_order = bill.expand_dict.get('channel', '')
    if channel_in_order != channel:
        raise MyappException('回调渠道与订单渠道不一致：订单 %s，回调 %s' % (channel_in_order, channel))
    if abs(float(notice.get('amount', 0) or 0) - float(bill.amount or 0)) > 0.001:
        raise MyappException('回调金额与订单金额不一致：回调 %s，订单 %s' % (notice.get('amount'), bill.amount))
    return settle_order(order_id)
