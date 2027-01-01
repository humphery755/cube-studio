"""账单支付（L36-7 / DOC-29）：/bill_modelview/api 账单列表/详情 + 余额支付 action。

账单行（Bill 表）为平台侧日结/充值/租赁记录：日结金额来自 OpenCost 成本分摊，
余额支付走本地账本（MyUser.balance，配置 Lago 时同步镜像钱包 void_credits）。
非 admin 仅可见/操作本人账单。
"""
import json

from flask import g, request
from flask_appbuilder.actions import action
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import appbuilder, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.utils.billing import payment

from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


class Bill_Filter(MyappFilter):
    """账单可见性：admin 全量，非 admin 仅本人账单。"""

    def apply(self, query, func):
        user = getattr(g, 'user', None)
        if user is not None and user.is_admin():
            return query
        if user is None:
            return query.filter(Bill.user_id == -1)
        return query.filter(Bill.user_id == user.id)


def bill_detail(bill):
    """账单详情：账单字段 + 明细项（details JSON）+ 费用汇总。"""
    expand = bill.expand_dict
    amount = float(bill.amount or 0)
    discount = float(bill.discount_amount or 0)
    voucher = float(bill.voucher or 0)
    balance_payment = float(bill.balance_payment or 0)
    details = []
    raw = (bill.details or '').strip()
    if raw:
        parsed = json.loads(raw)  # 非法 JSON 属于数据损坏，直接上抛
        if isinstance(parsed, dict):
            details = parsed.get('items', [])
        elif isinstance(parsed, list):
            details = parsed
    summary = {
        'amount': round(amount, 2),
        'discount_amount': round(discount, 2),
        'voucher': round(voucher, 2),
        'payable': round(amount - discount - voucher, 2),
        'balance_payment': round(balance_payment, 2),
        'pod_count': len(details) if isinstance(details, list) and details else expand.get('pod_count', 0),
    }
    return {
        'id': bill.id,
        'bill_id': bill.bill_id,
        'bill_type': bill.bill_type,
        'user_id': bill.user_id,
        'status': bill.status,
        'date': bill.date,
        'channel': expand.get('channel', ''),
        'details': details,
        'expand': expand,
        'summary': summary,
    }


class Bill_ModelView(MyappModelRestApi):
    route_base = '/bill_modelview/api'
    label_title = _('账单支付')
    datamodel = SQLAInterface(Bill)

    # 账单由日结/充值/租赁流程写入，视图只读 + 余额支付 action
    base_permissions = ['can_list', 'can_show']
    base_filters = [["id", Bill_Filter, lambda: []]]
    base_order = ('id', 'desc')
    order_columns = ['id', 'date']
    list_columns = ['bill_id', 'bill_type', 'user', 'date', 'amount', 'discount_amount', 'voucher',
                    'balance_payment', 'status']
    show_columns = ['id', 'bill_id', 'bill_type', 'user', 'date', 'amount', 'discount_amount', 'voucher',
                    'balance_payment', 'status', 'details', 'expand']
    label_columns = {
        'bill_id': _('订单号'),
        'bill_type': _('账单类型'),
        'user': _('用户'),
        'date': _('日期'),
        'amount': _('金额'),
        'discount_amount': _('优惠'),
        'voucher': _('代金券抵扣'),
        'balance_payment': _('余额支付'),
        'status': _('状态'),
        'channel': _('充值渠道'),
        'details': _('pod明细'),
        'expand': _('扩展参数'),
        'details_url': _('详情地址'),
    }
    description_columns = {
        'details_url': _('账单详情接口：/bill_modelview/api/detail/<bill_id>'),
    }

    def pre_show_res(self, result):
        data = result.get('data') or {}
        if data.get('id'):
            data['details_url'] = '/bill_modelview/api/detail/%s' % data['id']
        return result

    def pre_list_res(self, result):
        for row in result.get('data') or []:
            if isinstance(row, dict) and row.get('id'):
                row['details_url'] = '/bill_modelview/api/detail/%s' % row['id']
        return result

    @expose_api(description="账单详情（按项列出费用与汇总）", url="/detail/<int:bill_id>", methods=["GET", "POST"])
    def detail(self, bill_id):
        user = _current_user()
        if user is None:
            return self.response_error(401, message='no login')
        bill = db.session.query(Bill).get(bill_id)
        if bill is None or (not user.is_admin() and bill.user_id != user.id):
            return self.response_error(404, message='账单不存在：%s' % bill_id)
        return {"status": 0, "message": "success", "result": bill_detail(bill)}

    @action("pay", "余额支付", "使用账户余额支付选中账单", "fa-credit-card", single=False)
    def pay(self, items):
        user = _current_user()
        if user is None:
            return {"ok": False, "message": "未登录"}
        results = []
        for item in items:
            try:
                results.append(payment.pay_bill_by_balance(item.id, user))
            except MyappException as e:
                results.append({"ok": False, "bill_id": item.id, "paid": False, "message": str(e)})
        return json.dumps(results, ensure_ascii=False, indent=4)


appbuilder.add_api(Bill_ModelView)
