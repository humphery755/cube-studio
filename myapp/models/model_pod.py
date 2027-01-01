import datetime
import json

from flask_appbuilder import Model
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase


class Pod(Model, MyappModelBase):
    """pod 计量明细（计费族）：记录每个用户 pod 的起止时间与资源申请。

    采集进程：myapp/tools/watch_pod.py；计费：price 属性调用 conf['PRICE_FUN'](pod) 取每小时单价。
    字段与官方文档「数据库结构 - 项目计费与账户」pod 表一致。
    """

    __tablename__ = 'pod'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), default='', comment='名称')
    cluster = Column(String(200), default='', comment='集群')
    namespace = Column(String(200), default='', comment='命名空间')
    project_id = Column(Integer, ForeignKey('project.id'), nullable=True, comment='项目组id')
    user_id = Column(Integer, ForeignKey('ab_user.id'), nullable=True, comment='用户id')
    project = relationship('Project', foreign_keys=[project_id], lazy='selectin')
    user = relationship('MyUser', foreign_keys=[user_id], lazy='selectin')
    labels = Column(String(2000), default='', comment='标签')
    annotations = Column(String(2000), default='', comment='注释')
    node_selector = Column(String(200), default='', comment='机型')
    status = Column(String(200), default='', comment='状态')
    org = Column(String(200), default='', comment='资源组')
    pod_type = Column(String(200), default='', comment='pod类型')
    host = Column(String(200), default='', comment='主机ip')
    resource = Column(String(200), default='{}', comment='资源申请 JSON：cpu/memory/gpu')
    start_time = Column(String(200), default='', comment='开始时间')
    end_time = Column(String(200), default='', comment='结束时间')
    changed_on = Column(DateTime, default=datetime.datetime.now, onupdate=datetime.datetime.now, nullable=True, comment='修改时间')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @staticmethod
    def _parse_time(value):
        if not value:
            return None
        return datetime.datetime.strptime(value, '%Y-%m-%d %H:%M:%S')

    @property
    def resource_dict(self):
        """resource 字段 JSON 解析（cpu/memory/gpu）；非法 JSON 属于数据损坏，直接上抛。"""
        return json.loads(self.resource) if self.resource else {}

    @property
    def duration_hours(self):
        """运行时长（小时）；end_time 为空表示仍在运行，按当前时间计。"""
        start = self._parse_time(self.start_time)
        if not start:
            return 0.0
        end = self._parse_time(self.end_time) or datetime.datetime.now()
        seconds = (end - start).total_seconds()
        return round(max(seconds, 0) / 3600.0, 4)

    @property
    def price(self):
        """总价格：每小时单价 × 时长。未配置 PRICE_FUN 时按文档语义为 0；PRICE_FUN 自身异常上抛。"""
        from myapp import conf
        price_fun = conf.get('PRICE_FUN', None)
        if not price_fun or not self.start_time:
            return 0
        hourly = price_fun(self)
        if hourly is None:
            return 0
        return round(self.duration_hours * float(hourly), 2)
