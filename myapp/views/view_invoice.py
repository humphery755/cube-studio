"""发票管理（DOC-5）：/invoice_modelview/api 申请/审批流 + Lago 发票真源查询。

流程：用户提交开票申请（pending）→ 管理员通过（approved，同时在 Lago 开具一次性发票，
发票号写回 expand）或驳回（rejected，必须给驳回原因）。发票真源为 Lago；本地 invoice 表
保留申请与审批留痕。非 admin 仅可见本人申请。
"""
import datetime
import json

from flask import g, request
from flask_appbuilder.actions import action
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import appbuilder, db
from myapp.exceptions import MyappException
from myapp.models.model_invoice import Invoice
from myapp.security import MyUser
from myapp.utils.billing import lago

from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

TIME_FORMAT = '%Y-%m-%d %H:%M:%S'


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


class Invoice_Filter(MyappFilter):
    """发票申请可见性：admin 全量，非 admin 仅本人提交的申请。"""

    def apply(self, query, func):
        user = getattr(g, 'user', None)
        if user is not None and user.is_admin():
            return query
        if user is None:
            return query.filter(Invoice.created_by_fk == -1)
        return query.filter(Invoice.created_by_fk == user.id)


def validate_invoice_apply(data):
    """开票申请校验：抬头/内容/方式必填，金额 > 0。返回清洗后的字段 dict。"""
    header = str(data.get('header', '') or '').strip()
    content = str(data.get('content', '') or '').strip()
    method = str(data.get('method', '') or '').strip()
    if not header:
        raise MyappException('发票抬头不能为空')
    if not content:
        raise MyappException('开票内容不能为空')
    if not method:
        raise MyappException('开票方式不能为空')
    try:
        amount = round(float(data.get('amount', 0) or 0), 2)
    except (TypeError, ValueError):
        raise MyappException('发票金额格式错误：%s' % data.get('amount'))
    if amount <= 0:
        raise MyappException('发票金额必须大于 0')
    return {'header': header, 'content': content, 'method': method,
            'amount': str(amount), 'property': str(data.get('property', '') or '')}


def create_invoice_apply(data, user, session=None):
    """创建开票申请（status=pending，申请人=当前用户）。"""
    session = session or db.session
    fields = validate_invoice_apply(data)
    invoice = Invoice(
        apply_date=datetime.datetime.now().strftime(TIME_FORMAT),
        header=fields['header'], content=fields['content'], method=fields['method'],
        amount=fields['amount'], property=fields['property'],
        status='pending', rejection='', created_by_fk=user.id, changed_by_fk=user.id,
    )
    try:
        session.add(invoice)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return invoice


def approve_invoice(invoice_id, user, session=None):
    """管理员通过开票申请：仅 pending 可通过；同时在 Lago 开具发票（发票真源）。"""
    session = session or db.session
    try:
        invoice = session.query(Invoice).filter(Invoice.id == invoice_id).with_for_update().first()
        if invoice is None:
            raise MyappException('发票申请不存在：%s' % invoice_id)
        if not user.is_admin():
            raise MyappException('仅管理员可审批发票申请')
        if invoice.status != 'pending':
            raise MyappException('仅待审批的发票申请可通过（当前状态：%s）' % invoice.status)
        applicant = session.query(MyUser).filter(MyUser.id == invoice.created_by_fk).first()
        if applicant is None:
            raise MyappException('发票申请缺少申请人：%s' % invoice_id)
        lago_invoice = lago.create_invoice(applicant, invoice.content,
                                           int(round(float(invoice.amount or 0) * 100)))
        expand = invoice.expand_dict
        expand['lago_invoice_id'] = lago_invoice.get('lago_id', '')
        expand['lago_invoice_number'] = lago_invoice.get('number', '')
        invoice.expand = json.dumps(expand, ensure_ascii=False)
        invoice.status = 'approved'
        invoice.rejection = ''
        invoice.changed_by_fk = user.id
        session.commit()
    except Exception:
        session.rollback()
        raise
    return invoice


def reject_invoice(invoice_id, user, reason, session=None):
    """管理员驳回开票申请：必须给出驳回原因，仅 pending 可驳回。"""
    session = session or db.session
    reason = str(reason or '').strip()
    try:
        invoice = session.query(Invoice).filter(Invoice.id == invoice_id).with_for_update().first()
        if invoice is None:
            raise MyappException('发票申请不存在：%s' % invoice_id)
        if not user.is_admin():
            raise MyappException('仅管理员可审批发票申请')
        if invoice.status != 'pending':
            raise MyappException('仅待审批的发票申请可驳回（当前状态：%s）' % invoice.status)
        if not reason:
            raise MyappException('驳回必须填写驳回原因')
        invoice.status = 'rejected'
        invoice.rejection = reason[:200]
        invoice.changed_by_fk = user.id
        session.commit()
    except Exception:
        session.rollback()
        raise
    return invoice


def _reject_reason():
    data = request.get_json(silent=True) or {}
    return str(data.get('rejection', '') or data.get('reason', '') or request.args.get('rejection', ''))


class Invoice_ModelView(MyappModelRestApi):
    route_base = '/invoice_modelview/api'
    label_title = _('发票管理')
    datamodel = SQLAInterface(Invoice)

    base_permissions = ['can_add', 'can_show', 'can_list']
    base_filters = [["id", Invoice_Filter, lambda: []]]
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['id', 'apply_date', 'content', 'header', 'amount', 'method', 'property',
                    'status', 'status_label', 'rejection', 'creator']
    show_columns = ['id', 'apply_date', 'content', 'header', 'amount', 'method', 'property',
                    'status', 'status_label', 'rejection', 'expand', 'creator', 'created_on']
    add_columns = ['content', 'header', 'amount', 'method', 'property']
    edit_columns = add_columns
    search_columns = ['header', 'content', 'status']
    label_columns = {
        'apply_date': _('申请时间'),
        'content': _('开票内容'),
        'header': _('发票抬头'),
        'amount': _('发票金额'),
        'method': _('开票方式'),
        'property': _('发票性质'),
        'status': _('状态'),
        'status_label': _('状态说明'),
        'rejection': _('驳回原因'),
        'creator': _('申请人'),
        'expand': _('扩展参数'),
    }
    description_columns = {
        'amount': _('发票金额（元），必须大于 0'),
        'method': _('开票方式：电子发票 / 纸质发票'),
    }

    def pre_add(self, item):
        user = _current_user()
        if user is None:
            raise MyappException('未登录')
        fields = validate_invoice_apply({
            'header': item.header, 'content': item.content, 'amount': item.amount,
            'method': item.method, 'property': item.property})
        item.header = fields['header']
        item.content = fields['content']
        item.method = fields['method']
        item.amount = fields['amount']
        item.property = fields['property']
        item.status = 'pending'
        item.rejection = ''
        item.apply_date = datetime.datetime.now().strftime(TIME_FORMAT)
        if item.created_by_fk is None:
            item.created_by_fk = user.id

    @expose_api(description="提交开票申请", url="/apply", methods=["POST"])
    def apply(self):
        user = _current_user()
        if user is None:
            return self.response_error(401, message='no login')
        data = request.get_json(silent=True) or {}
        try:
            invoice = create_invoice_apply(data, user)
        except MyappException as e:
            return self.response_error(400, message=str(e))
        return {"status": 0, "message": "success",
                "result": {"id": invoice.id, "status": invoice.status, "amount": invoice.amount}}

    @action("approve", "通过", "管理员通过发票申请并在 Lago 开具发票", "fa-check", single=False)
    def approve(self, items):
        user = _current_user()
        if user is None:
            return {"ok": False, "message": "未登录"}
        results = []
        for item in items:
            try:
                row = approve_invoice(item.id, user)
                results.append({"ok": True, "id": row.id, "message": "已通过"})
            except MyappException as e:
                results.append({"ok": False, "id": item.id, "message": str(e)})
        return json.dumps(results, ensure_ascii=False, indent=4)

    @action("reject", "驳回", "管理员驳回发票申请（需填写驳回原因）", "fa-times", single=False)
    def reject(self, items):
        user = _current_user()
        if user is None:
            return {"ok": False, "message": "未登录"}
        reason = _reject_reason()
        results = []
        for item in items:
            try:
                row = reject_invoice(item.id, user, reason)
                results.append({"ok": True, "id": row.id, "message": "已驳回"})
            except MyappException as e:
                results.append({"ok": False, "id": item.id, "message": str(e)})
        return json.dumps(results, ensure_ascii=False, indent=4)

    @expose_api(description="Lago 发票列表（发票真源）", url="/lago_invoices", methods=["GET"])
    def lago_invoices(self):
        user = _current_user()
        if user is None:
            return self.response_error(401, message='no login')
        try:
            invoices = lago.list_invoices(user=None if user.is_admin() else user)
        except MyappException as e:
            return self.response_error(400, message=str(e))
        return {"status": 0, "message": "success", "result": invoices}


appbuilder.add_api(Invoice_ModelView)
