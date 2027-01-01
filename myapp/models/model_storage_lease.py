import json

from flask_appbuilder import Model
from sqlalchemy import Boolean, Column, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable


# 存储租赁（用户 workspace / 共享盘）：PVC 后端（PVC 名 storagelease-{id}），按 GB·小时事件分段计费。
# workspace：每 用户+集群 唯一、惰性自动创建、仅可扩容（删数据走释放端点）；普通共享盘 v1 预留不开放。
class StorageLease(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'storage_lease'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), nullable=False, default='', comment='名称')
    user_id = Column(Integer, ForeignKey('ab_user.id'), nullable=True, comment='用户id')
    user = relationship('MyUser', foreign_keys=[user_id], lazy='selectin')
    cluster = Column(String(200), nullable=False, default='', comment='集群')
    is_workspace = Column(Boolean, nullable=False, default=False, comment='是否用户 workspace（每用户+集群唯一）')
    size = Column(Float, nullable=False, default=0, comment='容量（GB）')
    mount_path = Column(String(300), nullable=False, default='', comment='容器内挂载点')
    pvc_name = Column(String(200), nullable=False, default='', comment='PVC 名称：storagelease-{id}')
    status = Column(String(50), nullable=False, default='active', comment='状态：active/released')
    expand = Column(Text, nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @property
    def expand_dict(self):
        """expand 字段 JSON 解析；非法 JSON 属于数据损坏，直接上抛。"""
        return json.loads(self.expand) if self.expand else {}
