import datetime
import json
import logging

from flask import g, request
from flask_appbuilder.actions import action
from flask_babel import lazy_gettext as _

from myapp import app, appbuilder, db
from myapp.models.model_approval import Approval

from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

logger = logging.getLogger(__name__)

# G3-3 审批流（04-管理.md G3-3，DOC-1）：任务资源审批单列表 + 同意/拒绝/撤销。
# 门禁：admin 或当前阶段审批人可 同意/拒绝；申请人或 admin 可 撤销（仅 pending）。

APPROVAL_STATUS = {
    'pending': '待审批', 'approved': '已同意', 'rejected': '已拒绝',
    'canceled': '已撤销', 'consumed': '已放行',
}


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


def _is_approver(item, user):
    """当前阶段审批人判定：admin 恒过；否则看是否在当前阶段 approvers 中。"""
    if user.is_admin():
        return True
    return user.username in item.current_approvers()


def _is_creator(item, user):
    if user.is_admin():
        return True
    creator = getattr(item, 'created_by', None)
    return bool(creator) and getattr(creator, 'username', '') == user.username


def _opinion():
    data = request.get_json(silent=True) or {}
    return str(data.get('opinion', request.args.get('opinion', '')))[:500]


class Approval_ModelView(MyappModelRestApi):
    route_base = '/approval_modelview/api'
    label_title = _('审批中心')
    datamodel = SQLAInterface(Approval)

    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['name', 'type', 'related_object', 'current_stage', 'status', 'create_time']
    show_columns = ['id', 'name', 'type', 'related_object', 'apply_json', 'stages_html',
                    'current_stage', 'status', 'created_on']
    add_columns = ['name', 'type', 'related_object', 'apply_json', 'stages']
    edit_columns = ['name', 'related_object', 'apply_json', 'stages', 'status']

    label_columns = {
        "name": _("申请标题"),
        "type": _("申请类型"),
        "related_object": _("关联对象"),
        "apply_json": _("申请参数"),
        "stages": _("审批阶段"),
        "stages_html": _("审批阶段"),
        "current_stage": _("当前阶段"),
        "status": _("状态"),
        "create_time": _("申请时间"),
        "created_on": _("创建时间"),
    }
    description_columns = {
        "apply_json": _('申请参数 JSON（requested 申请资源为放行匹配指纹，同人同申请匹配已同意即可消费放行）'),
    }

    def pre_add(self, item):
        if not item.stages:
            item.stages = json.dumps([{"name": '审批', "approvers": ['admin'],
                                       "status": 'pending', "opinion": '', "time": ''}],
                                     ensure_ascii=False)
        item.status = 'pending'
        item.current_stage = 0

    def pre_update(self, item):
        # 仅允许修改待审批单；非申请人/非 admin 不可改
        src = self.src_item_json or {}
        if src.get('status') and src['status'] != 'pending':
            raise ValueError('仅待审批单可修改')
        user = _current_user()
        if user is None or (not _is_creator(self.datamodel.get(item.id), user) and not user.is_admin()):
            raise ValueError('仅申请人或管理员可修改待审批单')

    @action("approve", "同意", "审批人同意当前阶段，终止阶段审批通过", "fa-check", single=False)
    def approve(self, items):
        user = _current_user()
        if user is None:
            return {"ok": False, "message": "未登录"}
        results = []
        for item in items:
            results.append(self._advance(item, user, approved=True))
        return json.dumps(results, ensure_ascii=False, indent=4)

    @action("reject", "拒绝", "审批人拒绝当前审批单", "fa-times", single=False)
    def reject(self, items):
        user = _current_user()
        if user is None:
            return {"ok": False, "message": "未登录"}
        results = []
        for item in items:
            results.append(self._reject_one(item, user))
        return json.dumps(results, ensure_ascii=False, indent=4)

    @action("cancel", "撤销", "申请人撤销待审批单", "fa-undo", single=False)
    def cancel(self, items):
        user = _current_user()
        if user is None:
            return {"ok": False, "message": "未登录"}
        results = []
        for item in items:
            if item.status != 'pending':
                results.append({"ok": False, "id": item.id, "message": "仅待审批单可撤销"})
                continue
            if not _is_creator(item, user):
                results.append({"ok": False, "id": item.id, "message": "仅申请人或管理员可撤销"})
                continue
            item.status = 'canceled'
            db.session.commit()
            results.append({"ok": True, "id": item.id, "message": "已撤销"})
        return json.dumps(results, ensure_ascii=False, indent=4)

    def _advance(self, item, user, approved):
        if item.status != 'pending':
            return {"ok": False, "id": item.id, "message": "仅待审批单可审批"}
        if not _is_approver(item, user):
            return {"ok": False, "id": item.id, "message": "您不是当前阶段审批人"}
        stages = item.stage_list()
        if not stages or not (0 <= item.current_stage < len(stages)):
            return {"ok": False, "id": item.id, "message": "审批阶段配置异常"}
        stage = stages[item.current_stage]
        stage['status'] = 'approved'
        stage['opinion'] = _opinion()
        stage['time'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        if item.current_stage == len(stages) - 1:
            # 最后阶段通过 → 整体通过
            item.stages = json.dumps(stages, ensure_ascii=False)
            item.status = 'approved'
        else:
            item.current_stage += 1
            stages[item.current_stage]['status'] = 'pending'
            item.stages = json.dumps(stages, ensure_ascii=False)
        db.session.commit()
        if item.status == 'approved':
            from myapp.project import push_resource_approve
            push_resource_approve(result='approved', describe=item.name + ' 审批已通过（放行）')
        return {"ok": True, "id": item.id, "message": "审批通过" if item.status == 'approved' else "阶段通过"}

    def _reject_one(self, item, user):
        if item.status != 'pending':
            return {"ok": False, "id": item.id, "message": "仅待审批单可拒绝"}
        if not _is_approver(item, user):
            return {"ok": False, "id": item.id, "message": "您不是当前阶段审批人"}
        stages = item.stage_list()
        if stages and 0 <= item.current_stage < len(stages):
            stage = stages[item.current_stage]
            stage['status'] = 'rejected'
            stage['opinion'] = _opinion()
            stage['time'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            item.stages = json.dumps(stages, ensure_ascii=False)
        item.status = 'rejected'
        db.session.commit()
        from myapp.project import push_resource_approve
        push_resource_approve(result='rejected', describe=item.name + ' 审批被拒绝')
        return {"ok": True, "id": item.id, "message": "已拒绝"}


appbuilder.add_api(Approval_ModelView)