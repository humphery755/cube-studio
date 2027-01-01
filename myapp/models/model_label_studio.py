import datetime
import json

from flask_appbuilder import Model
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable

# 标注平台（Label Studio）平台侧管理（WP-K：L45-1~4、L45-9、L74-1）：
# 平台只保留 LS（部署为 OSS fork）没有的能力——项目组绑定与项目状态、任务分配池、审核结论/打分、质量统计；
# 成员角色 / webhook / 存储 / 导入导出 / 标注分布（agreement）一律经 myapp/utils/label_studio_client.py 调 LS API。

PROJECT_STATUS_ANNOTATING = 'annotating'
PROJECT_STATUS_PAUSED = 'paused'
PROJECT_STATUS_COMPLETED = 'completed'
PROJECT_STATUSES = (PROJECT_STATUS_ANNOTATING, PROJECT_STATUS_PAUSED, PROJECT_STATUS_COMPLETED)

ASSIGNMENT_STATUSES = ('assigned', 'in_progress', 'submitted', 'reviewed')
REVIEW_DECISIONS = ('approved', 'rejected')


class LabelProject(Model, AuditMixinNullable, MyappModelBase):
    """标注项目平台侧绑定：LS 项目 ↔ 平台项目组（权限隔离）+ 平台项目状态（标注中/暂停/完成）。

    LS fork 项目模型没有独立状态列与 workspace 字段，平台状态与项目组归属以本表为准。
    """

    __tablename__ = 'label_project'

    id = Column(Integer, primary_key=True, comment='id主键')
    ls_project_id = Column(Integer, nullable=False, unique=True, comment='Label Studio 项目 id')
    project_id = Column(Integer, ForeignKey('project.id'), nullable=True, comment='平台项目组 id（权限隔离范围）')
    project = relationship('Project', foreign_keys=[project_id], lazy='selectin')
    title = Column(String(200), nullable=False, default='', comment='标注项目名称（LS 同步缓存）')
    status = Column(String(32), nullable=False, default=PROJECT_STATUS_ANNOTATING,
                    comment='平台侧项目状态：annotating/paused/completed')
    task_number = Column(Integer, nullable=False, default=0, comment='任务总数缓存（webhook 同步）')
    finished_task_number = Column(Integer, nullable=False, default=0, comment='已完成任务数缓存（webhook 同步）')
    last_synced_on = Column(DateTime, nullable=True, comment='最近一次同步 LS 状态的时间')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    __table_args__ = (
        UniqueConstraint('ls_project_id', name='uq_label_project_ls_project_id'),
    )

    def __repr__(self):
        return self.title or str(self.ls_project_id)

    @property
    def expand_dict(self):
        """expand 字段 JSON 解析；非法 JSON 属于数据损坏，直接上抛。"""
        return json.loads(self.expand) if self.expand else {}


class LabelAssignment(Model, AuditMixinNullable, MyappModelBase):
    """标注任务分配：LS 项目下某任务分配给平台用户。

    LS OSS 无任务分配（assignee）能力（LSE 专有），分配池与状态跟踪由平台维护；
    每任务至多一条分配记录（释放即删除记录；驳回后重新分配改写原记录）。
    """

    __tablename__ = 'label_assignment'

    id = Column(Integer, primary_key=True, comment='id主键')
    ls_project_id = Column(Integer, nullable=False, index=True, comment='Label Studio 项目 id')
    ls_task_id = Column(Integer, nullable=False, index=True, comment='Label Studio 任务 id')
    assignee_id = Column(Integer, ForeignKey('ab_user.id'), nullable=False, comment='平台指派用户 id')
    assignee = relationship('MyUser', foreign_keys=[assignee_id], lazy='selectin')
    status = Column(String(32), nullable=False, default='assigned',
                    comment='分配状态：assigned/in_progress/submitted/reviewed')
    due_date = Column(DateTime, nullable=True, comment='截止时间')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    __table_args__ = (
        UniqueConstraint('ls_project_id', 'ls_task_id', name='uq_label_assignment_project_task'),
    )

    def __repr__(self):
        return 'task#%s -> user#%s(%s)' % (self.ls_task_id, self.assignee_id, self.status)


class LabelReview(Model, AuditMixinNullable, MyappModelBase):
    """标注审核记录：审核员对某任务标注的核定结论与打分。

    LS OSS 无审核标记/打分（LSE 的 annotation review 未包含在部署 fork 中），
    审核以平台记录为准，并向 LS 标注回写 reviewed / last_action（见 label_studio_client.review_annotation）。
    assignee_id 固化被审核标注人，避免任务重新分配后历史审核归属漂移。
    """

    __tablename__ = 'label_review'

    id = Column(Integer, primary_key=True, comment='id主键')
    ls_project_id = Column(Integer, nullable=False, index=True, comment='Label Studio 项目 id')
    ls_task_id = Column(Integer, nullable=False, index=True, comment='Label Studio 任务 id')
    ls_annotation_id = Column(Integer, nullable=True, comment='Label Studio 标注 id（回写 reviewed 的目标）')
    assignee_id = Column(Integer, ForeignKey('ab_user.id'), nullable=False, comment='被审核的标注人用户 id')
    assignee = relationship('MyUser', foreign_keys=[assignee_id], lazy='selectin')
    reviewer_id = Column(Integer, ForeignKey('ab_user.id'), nullable=False, comment='审核员用户 id')
    reviewer = relationship('MyUser', foreign_keys=[reviewer_id], lazy='selectin')
    decision = Column(String(32), nullable=False, comment='审核结论：approved/rejected')
    score = Column(Float, nullable=True, comment='质量得分（0-100）')
    comment = Column(Text, nullable=True, default='', comment='审核意见')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return 'task#%s %s by user#%s' % (self.ls_task_id, self.decision, self.reviewer_id)


class LabelQuality(Model, AuditMixinNullable, MyappModelBase):
    """标注质量统计：按（LS 项目, 标注用户）聚合提交/通过/驳回数与平均分。

    质量分 = 审核通过率 × 平均得分（0-100），由 recalculate_quality 按审核动作/提交事件重算。
    """

    __tablename__ = 'label_quality'

    id = Column(Integer, primary_key=True, comment='id主键')
    ls_project_id = Column(Integer, nullable=False, index=True, comment='Label Studio 项目 id')
    user_id = Column(Integer, ForeignKey('ab_user.id'), nullable=False, comment='标注用户 id')
    user = relationship('MyUser', foreign_keys=[user_id], lazy='selectin')
    submitted_count = Column(Integer, nullable=False, default=0, comment='已提交（含已审核）的分配任务数')
    approved_count = Column(Integer, nullable=False, default=0, comment='审核通过数')
    rejected_count = Column(Integer, nullable=False, default=0, comment='审核驳回数')
    avg_score = Column(Float, nullable=False, default=0.0, comment='平均得分（0-100）')
    last_calculated_on = Column(DateTime, nullable=True, comment='最近重算时间')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    __table_args__ = (
        UniqueConstraint('ls_project_id', 'user_id', name='uq_label_quality_project_user'),
    )

    def __repr__(self):
        return 'project#%s user#%s score=%s' % (self.ls_project_id, self.user_id, self.quality_score)

    @property
    def quality_score(self):
        """质量分 = 审核通过率 × 平均得分（尚无审核记录时为 0）。"""
        reviewed = (self.approved_count or 0) + (self.rejected_count or 0)
        if reviewed <= 0:
            return 0.0
        pass_rate = (self.approved_count or 0) / float(reviewed)
        return round(pass_rate * (self.avg_score or 0.0), 2)


def recalculate_quality(ls_project_id, extra_user_ids=None):
    """按分配与审核记录重算某 LS 项目的质量统计行（单一事实来源，增量不漂移）。

    纳入的用户 = 该项目分配记录里的标注人 ∪ 审核记录里固化的标注人 ∪ extra_user_ids。
    只 flush 不 commit，由调用方在业务事务里提交。
    """
    from myapp import db

    ls_project_id = int(ls_project_id)
    user_ids = {r[0] for r in db.session.query(LabelAssignment.assignee_id)
                .filter(LabelAssignment.ls_project_id == ls_project_id).distinct()}
    user_ids |= {r[0] for r in db.session.query(LabelReview.assignee_id)
                 .filter(LabelReview.ls_project_id == ls_project_id).distinct()}
    user_ids |= {int(uid) for uid in (extra_user_ids or ())}

    now = datetime.datetime.now()
    rows = []
    for user_id in sorted(user_ids):
        row = (db.session.query(LabelQuality)
               .filter_by(ls_project_id=ls_project_id, user_id=user_id).first())
        if row is None:
            row = LabelQuality(ls_project_id=ls_project_id, user_id=user_id,
                               submitted_count=0, approved_count=0, rejected_count=0, avg_score=0.0)
            db.session.add(row)
        submitted = (db.session.query(LabelAssignment)
                     .filter_by(ls_project_id=ls_project_id, assignee_id=user_id)
                     .filter(LabelAssignment.status.in_(('submitted', 'reviewed')))
                     .count())
        reviews = (db.session.query(LabelReview)
                   .filter_by(ls_project_id=ls_project_id, assignee_id=user_id).all())
        scores = [float(r.score) for r in reviews if r.score is not None]
        row.submitted_count = submitted
        row.approved_count = sum(1 for r in reviews if r.decision == 'approved')
        row.rejected_count = sum(1 for r in reviews if r.decision == 'rejected')
        row.avg_score = round(sum(scores) / len(scores), 2) if scores else 0.0
        row.last_calculated_on = now
        rows.append(row)
    db.session.flush()
    return rows
