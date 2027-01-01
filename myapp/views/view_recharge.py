"""账户充值（/recharge_modelview/api）：账户信息、订单创建、状态查询、对公确认、渠道回调。

- 订单落本地 bill 表（充值订单 + 幂等记录），渠道支付走官方 SDK（wechatpayv3 / alipay-sdk-python）
- 唯一入账出口 recharge.settle_order（行锁 + 状态判断，重复回调/确认不重复入账）
- /notify/<channel> 为支付渠道回调，需在 myapp/__init__.py static_urls 放行匿名访问（接线清单）
"""
from flask import g, request
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import appbuilder
from myapp.exceptions import MyappException
from myapp.utils.billing import recharge

from .baseFormApi import MyappFormRestApi


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


def _notify_payload(channel):
    """回调入参：微信为原始 body + headers（SDK 验签需要原文）；支付宝为表单/JSON/query 参数。"""
    if channel == 'wechat':
        return request.get_data(as_text=True), request.headers
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data, request.headers
    payload = request.form.to_dict() or request.args.to_dict()
    return payload, request.headers


class Recharge_ModelView(MyappFormRestApi):
    route_base = '/recharge_modelview/api'
    label_title = _('充值')
    base_permissions = ['can_list']

    @expose_api(description="账户信息：余额/汇款识别码/对公账户", url="/account", methods=["GET"])
    def account(self):
        user = _current_user()
        if user is None:
            return self.response(401, status=1, message='no login', result={})
        return {"status": 0, "message": "success", "result": recharge.account_info(user)}

    @expose_api(description="创建充值订单（wechat/alipay/offline）", url="/order/create", methods=["POST"])
    def order_create(self):
        user = _current_user()
        if user is None:
            return self.response(401, status=1, message='no login', result={})
        data = request.get_json(silent=True) or {}
        try:
            bill, pay_info = recharge.create_order(user, data.get('amount'), data.get('channel', 'wechat'))
        except MyappException as e:
            return self.response(400, status=1, message=str(e), result={})
        return {"status": 0, "message": "success", "result": {
            "order_id": bill.bill_id,
            "status": bill.status,
            "amount": float(bill.amount or 0),
            "date": bill.date,
            "channel": pay_info.get('channel', ''),
            "pay_info": pay_info,
        }}

    @expose_api(description="查询充值订单状态", url="/order/status/<string:order_id>", methods=["GET"])
    def order_status(self, order_id):
        user = _current_user()
        if user is None:
            return self.response(401, status=1, message='no login', result={})
        try:
            info = recharge.order_status(order_id)
        except MyappException as e:
            return self.response(404, status=1, message=str(e), result={})
        bill = recharge.find_order(order_id)
        if not user.is_admin() and bill.user_id != user.id:
            return self.response(404, status=1, message='充值订单不存在：%s' % order_id, result={})
        return {"status": 0, "message": "success", "result": info}

    @expose_api(description="管理员确认对公汇款到账", url="/order/confirm/<string:order_id>", methods=["POST"])
    def order_confirm(self, order_id):
        user = _current_user()
        if user is None:
            return self.response(401, status=1, message='no login', result={})
        if not user.is_admin():
            return self.response(403, status=1, message='仅管理员可确认对公汇款到账', result={})
        try:
            result = recharge.confirm_offline_order(order_id)
        except MyappException as e:
            return self.response(400, status=1, message=str(e), result={})
        return {"status": 0, "message": "success", "result": result}

    @expose_api(description="支付渠道异步回调", url="/notify/<string:channel>", methods=["GET", "POST"])
    def notify(self, channel):
        payload, headers = _notify_payload(channel)
        try:
            result = recharge.handle_notify(channel, payload, headers=headers)
        except MyappException as e:
            return self.response(400, status=1, message=str(e), result={})
        return {"status": 0, "message": "success", "result": result}


appbuilder.add_api(Recharge_ModelView)
