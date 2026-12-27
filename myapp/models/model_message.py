from flask_babel import lazy_gettext as _
from flask_appbuilder import Model
from sqlalchemy import String, Column, Integer, Text, Boolean

from myapp.models.helpers import AuditMixinNullable
from myapp.models.base import MyappModelBase


# 消息记录（04-管理.md G3-2）：推送/转发的留存 → 首页未读轮询与消息列表读取的单一来源。
# receiver 存单个接收人 token：用户名 或 'all'（平台广播）。广播行是共享已读状态——
# 任一用户标记已读即清整行（平台级公告语义）；定向行按各自用户名独立已读。
# status：success/failed，G3-1 推送失败的失败态与 err_msg 落此表（供审批流错误面可见）。
class Message(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'message'

    id = Column(Integer, primary_key=True, comment='id主键')
    level = Column(String(20), nullable=False, default='info', comment='级别：info/warning/error')
    title = Column(String(200), nullable=False, default='', comment='标题')
    message = Column(Text(65536), nullable=False, default='', comment='内容')
    source = Column(String(100), nullable=False, default='', comment='来源：渠道名/pushgateway/approval等')
    receiver = Column(String(100), nullable=False, default='', comment='接收人：用户名或all(平台广播)')
    unread = Column(Boolean, default=True, comment='是否未读（True=未读）')
    status = Column(String(20), nullable=False, default='success', comment='推送状态：success/failed')
    err_msg = Column(Text(2000), nullable=True, comment='失败原因')
    link = Column(String(500), nullable=True, comment='跳转链接')

    def __repr__(self):
        return self.title or str(self.id)

    @property
    def create_time(self):
        if self.created_on:
            return self.created_on.strftime("%Y-%m-%d %H:%M:%S")