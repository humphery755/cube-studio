import datetime
import json

from flask_babel import lazy_gettext as _
from flask_appbuilder import Model
from sqlalchemy import String, Column, Integer, Text

from myapp.models.helpers import AuditMixinNullable
from myapp.models.base import MyappModelBase

# 审批流（04-管理.md G3-3，DOC-1）：资源提额/超限任务等治理入口。
# 首版唯一消费点：任务提交超并行配额时挂起待审批（view_task 挂 task_approve_hook，
# ENABLE_TASK_APPROVE 默认 False=行为与现状一致）。
# 状态流：pending → approved / rejected / canceled；approved → consumed（放行消费后）。


def default_stages():
    """默认单阶段审批：审批人取 TASK_APPROVE_RECEIVERS（空=admin 平台管理员）。"""
    from myapp import conf
    receivers = [x.strip() for x in str(conf.get('TASK_APPROVE_RECEIVERS', '')).split(',') if x.strip()]
    if not receivers:
        receivers = ['admin']
    return [{
        "name": '审批',
        "approvers": receivers,
        "status": 'pending',
        "opinion": '',
        "time": '',
    }]


class Approval(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'approval'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), nullable=False, default='', comment='申请标题')
    type = Column(String(50), nullable=False, default='task_resource', comment='申请类型：task_resource')
    related_object = Column(String(200), nullable=False, default='', comment='关联对象描述')
    apply_json = Column(Text(65536), nullable=False, default='{}', comment='申请参数 JSON（requested/org/project 等稳定指纹）')
    stages = Column(Text(65536), nullable=False, default='[]', comment='审批阶段 JSON：[{name,approvers,status,opinion,time}]')
    current_stage = Column(Integer, nullable=False, default=0, comment='当前阶段索引')
    status = Column(String(20), nullable=False, default='pending', comment='状态：pending/approved/rejected/canceled/consumed')
    expand = Column(Text(65536), nullable=True, comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @property
    def create_time(self):
        if self.created_on:
            return self.created_on.strftime("%Y-%m-%d %H:%M:%S")

    @property
    def stages_html(self):
        return '<pre><code>%s</code></pre>' % (self.stages or '[]')

    def stage_list(self):
        try:
            stages = json.loads(self.stages or '[]')
        except ValueError:
            return []
        return stages if isinstance(stages, list) else []

    def current_approvers(self):
        stages = self.stage_list()
        if 0 <= self.current_stage < len(stages):
            return stages[self.current_stage].get('approvers', []) or []
        return []

    def apply_data(self):
        try:
            apply_data = json.loads(self.apply_json or '{}')
        except ValueError:
            return {}
        return apply_data if isinstance(apply_data, dict) else {}

    def apply_fingerprint(self):
        """放行匹配指纹：requested 资源申请参数（用量/上限随运行变化，不参与匹配）。"""
        return self.apply_data().get('requested', {})


def task_approve_hook(pending):
    """check_parallel_quota 超限时的审批放行钩子（仅 ENABLE_TASK_APPROVE=True 时挂接）。

    pending: {usage, requested, limits, dimension, username, org, resource_type}。
    - 已同意且未消费的匹配审批单（同人+同申请指纹）→ 消费并放行（返回 True）；
    - 否则创建（或复用既有）待审批单 + push_resource_apply 推送审批人，
      并 raise MyappException 提示挂起待审批（区别于直接拒绝文案）。
    """
    from myapp import db, conf
    from myapp.exceptions import MyappException
    from myapp.project import push_resource_apply

    username = pending.get('username', '')
    org = pending.get('org', '')
    requested = pending.get('requested', {}) or {}
    dimension = pending.get('dimension', 'user')

    def _match(row):
        if row.type != 'task_resource' or row.status not in ('approved', 'pending'):
            return False
        data = row.apply_data()
        return data.get('username') == username and data.get('requested') == requested

    matched = db.session.query(Approval).filter_by(type='task_resource').all()
    matched = [row for row in matched if _match(row)]

    # 1) 已同意未消费 → 消费放行
    for row in matched:
        if row.status == 'approved':
            row.status = 'consumed'
            db.session.commit()
            return True

    # 2) 已有待审批单 → 复用不重复推送
    pending_row = next((row for row in matched if row.status == 'pending'), None)
    if not pending_row:
        pending_row = Approval(
            name='%s 申请任务资源（超%s上限）' % (username, pending.get('resource_type', '资源')),
            type='task_resource',
            related_object='任务资源申请',
            apply_json=json.dumps({
                'username': username,
                'requested': requested,
                'org': org,
                'dimension': dimension,
                'usage_snapshot': pending.get('usage', {}),
                'limits': pending.get('limits', {}),
            }, ensure_ascii=False),
            stages=json.dumps(default_stages(), ensure_ascii=False),
            current_stage=0,
            status='pending',
        )
        db.session.add(pending_row)
        db.session.commit()

    # 3) 推送审批人（G3-1 push_resource_apply；推送失败按系统错误上抛）
    approver_names = []
    stages = pending_row.stage_list()
    if stages:
        approver_names = stages[0].get('approvers', []) or ['admin']
    push_resource_apply(receivers=approver_names, describe=(
        '用户%s申请任务资源超限：申请 %s，当前已用 %s，上限 %s；审批单 id=%s，同意后重新提交即可放行' % (
            username, requested, pending.get('usage', {}), pending.get('limits', {}), pending_row.id
        )))
    raise MyappException(
        '并行%s资源超限：当前已用 %s，本次申请 %s，上限 %s。已创建审批单(id=%s)等待审批人处理，同意后重新提交即可放行'
        % (pending.get('resource_type', '资源'), pending.get('usage', {}), requested,
           pending.get('limits', {}), pending_row.id))


def get_task_approve_hook():
    """view_task 挂钩入口：ENABLE_TASK_APPROVE 开=审批放行钩子；关=None（行为与现状一致）。"""
    from myapp import conf
    if conf.get('ENABLE_TASK_APPROVE', False):
        return task_approve_hook
    return None