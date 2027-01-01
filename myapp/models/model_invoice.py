import json

from flask_appbuilder import Model
from sqlalchemy import Column, Integer, String, Text

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable

# 发票管理（DOC-5）：平台侧发票申请/审批流（pending → approved / rejected）。
# 字段与官方文档「数据库结构 - 项目计费与账户」invoice 表一致；申请人为 created_by_fk（审计列）。
# 发票真源为 Lago（开源计费平台）：审批通过后经 myapp/utils/billing/lago.py 在 Lago 开具一次性发票，
# 发票号/状态写回 expand；本表保留申请与审批留痕。

INVOICE_STATUS = {'pending': '待审批', 'approved': '已通过', 'rejected': '已驳回'}


class Invoice(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'invoice'

    id = Column(Integer, primary_key=True, comment='id主键')
    apply_date = Column(String(200), default='', comment='申请时间')
    content = Column(String(200), default='', comment='开票内容')
    header = Column(String(200), default='', comment='发票抬头')
    amount = Column(String(200), default='0', comment='发票金额')
    method = Column(String(200), default='', comment='开票方式')
    status = Column(String(200), default='pending', comment='状态：pending/approved/rejected')
    rejection = Column(String(200), default='', comment='驳回原因')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.header or str(self.id)

    @property
    def expand_dict(self):
        """expand 字段 JSON 解析；非法 JSON 属于数据损坏，直接上抛。"""
        return json.loads(self.expand) if self.expand else {}

    @property
    def creator(self):
        return self.created_by.username if self.created_by else ''

    @property
    def status_label(self):
        return INVOICE_STATUS.get(self.status, self.status)

    # 列名 property 与 Python 内建同名：置于全部 @property 方法之后，避免遮蔽装饰器
    property = Column(String(2000), default='', comment='发票性质')
