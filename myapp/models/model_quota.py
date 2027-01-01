from flask_appbuilder import Model
from sqlalchemy import Column, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable

# 配额管理（L36-1 残留）：对象级资源上限。
# 维度：CPU/内存/GPU 的「单任务上限」（max_task_*）、「并行任务总和上限」（max_parallel_*）、
# 「历史任务总和上限」（max_history_*，本自然月资源小时，由 quota_scenes 经 OpenCost 统计），0=不限。
# 范围：project_id 非空 + user_id 空 = 项目组配额；user_id 非空 = 用户配额（同项目下优先于项目组）。
# 优先级：用户配额行 > 项目组配额行 > 项目组 expand.max_parallel_resources > config 全局默认。


class Quota(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'quota'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), nullable=False, default='', comment='配额名称')
    project_id = Column(Integer, ForeignKey('project.id'), nullable=True, comment='项目组 id（空=不限项目组）')
    user_id = Column(Integer, ForeignKey('ab_user.id'), nullable=True, comment='用户 id（空=项目组级）')
    project = relationship('Project', foreign_keys=[project_id], lazy='selectin')
    user = relationship('MyUser', foreign_keys=[user_id], lazy='selectin')
    max_task_cpu = Column(Integer, nullable=False, default=0, comment='单任务 CPU 上限（0=不限）')
    max_task_mem = Column(Integer, nullable=False, default=0, comment='单任务内存上限 G（0=不限）')
    max_task_gpu = Column(Integer, nullable=False, default=0, comment='单任务 GPU 上限（0=不限）')
    max_parallel_cpu = Column(Integer, nullable=False, default=0, comment='并行任务 CPU 总和上限（0=不限）')
    max_parallel_mem = Column(Integer, nullable=False, default=0, comment='并行任务内存总和上限 G（0=不限）')
    max_parallel_gpu = Column(Integer, nullable=False, default=0, comment='并行任务 GPU 总和上限（0=不限）')
    max_history_cpu = Column(Integer, nullable=False, default=0, comment='历史任务 CPU 总和上限（本自然月资源小时，0=不限）')
    max_history_mem = Column(Integer, nullable=False, default=0, comment='历史任务内存总和上限（本自然月资源小时 G，0=不限）')
    max_history_gpu = Column(Integer, nullable=False, default=0, comment='历史任务 GPU 总和上限（本自然月资源小时，0=不限）')
    describe = Column(Text, default='', comment='描述')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @property
    def scope(self):
        parts = []
        if self.project:
            parts.append('项目组:%s' % self.project.name)
        if self.user:
            parts.append('用户:%s' % self.user.username)
        return ' / '.join(parts) or '-'
