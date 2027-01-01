import json

from flask_appbuilder import Model
from sqlalchemy import Column, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase


class Bill(Model, MyappModelBase):
    """账单（计费族）：日结账单 / 充值订单 / 租赁按天账单 / 存储租赁分段账单共用一张表。

    bill_type 存 expand.bill_type：day_bill（日结）/ recharge（充值订单）/ rental（租赁按天）/ storage_lease（存储租赁分段）。
    字段与官方文档「数据库结构 - 项目计费与账户」bill 表一致（金额列为字符串）。
    """

    __tablename__ = 'bill'

    id = Column(Integer, primary_key=True, comment='id主键')
    user_id = Column(Integer, ForeignKey('ab_user.id'), nullable=True, comment='用户id')
    user = relationship('MyUser', foreign_keys=[user_id], lazy='selectin')
    bill_id = Column(String(200), default='', comment='订单id')
    status = Column(String(200), default='', comment='状态')
    date = Column(String(200), default='', comment='日期')
    amount = Column(String(200), default='0', comment='金额')
    discount_amount = Column(String(200), default='0', comment='优惠')
    voucher = Column(String(200), default='0', comment='代金券抵扣')
    balance_payment = Column(String(200), default='0', comment='余额支付')
    details = Column(String(2000), default='', comment='pod明细')
    expand = Column(Text, nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.bill_id or str(self.id)

    @property
    def expand_dict(self):
        """expand 字段 JSON 解析；非法 JSON 属于数据损坏，直接上抛。"""
        return json.loads(self.expand) if self.expand else {}

    @property
    def bill_type(self):
        return self.expand_dict.get('bill_type', '')
