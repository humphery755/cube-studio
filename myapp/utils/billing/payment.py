"""账单余额支付：本地账本扣款（用户行锁）+ 配置 Lago 时镜像钱包 void_credits（幂等）。"""
import datetime
import json

from myapp import db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.security import MyUser
from myapp.utils.billing import lago

TIME_FORMAT = '%Y-%m-%d %H:%M:%S'


def payable_amount(bill):
    """账单应付金额（元）= 金额 - 优惠 - 代金券抵扣，保留 2 位。"""
    total = float(bill.amount or 0) - float(bill.discount_amount or 0) - float(bill.voucher or 0)
    if total < 0:
        raise MyappException('账单应付金额异常：%s' % bill.bill_id)
    return round(total, 2)


def pay_bill_by_balance(bill_id, user, session=None):
    """余额支付账单：锁账单行判状态 → 扣余额（用户行锁）→ 置已支付；重复支付不重复扣款。

    返回 {'bill_id', 'order_id', 'status', 'paid', 'amount', 'balance'}；paid=False 表示此前已支付。
    """
    session = session or db.session
    try:
        bill = session.query(Bill).filter(Bill.id == bill_id).with_for_update().first()
        if bill is None:
            raise MyappException('账单不存在：%s' % bill_id)
        if not user.is_admin() and bill.user_id != user.id:
            raise MyappException('只能支付本人的账单')
        if bill.bill_type == 'recharge':
            raise MyappException('充值订单无需余额支付，请完成充值支付或管理员确认到账')
        order_id = bill.bill_id
        owner = session.query(MyUser).filter(MyUser.id == bill.user_id).first()
        if owner is None:
            raise MyappException('账单所属用户不存在：%s' % bill_id)
        if bill.status == 'paid':
            return {'bill_id': bill.id, 'order_id': order_id, 'status': 'paid', 'paid': False,
                    'amount': float(bill.amount or 0), 'balance': owner.get_balance()}
        amount = payable_amount(bill)
        try:
            balance = owner.deduct_balance(amount, session=session)
        except ValueError as e:
            raise MyappException(str(e))
        if lago.lago_enabled():
            lago.void_credits(owner, amount, reference=order_id or str(bill.id))
        bill.status = 'paid'
        bill.balance_payment = str(amount)
        expand = bill.expand_dict
        expand['paid_at'] = datetime.datetime.now().strftime(TIME_FORMAT)
        expand['paid_by'] = user.username
        bill.expand = json.dumps(expand, ensure_ascii=False)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {'bill_id': bill_id, 'order_id': order_id, 'status': 'paid', 'paid': True,
            'amount': amount, 'balance': balance}
