"""Agent 配置模型（WP-J3：10-遗留问题处理记录 §3-2 chat-plugin / 官方菜单「Agent配置」）。

Agent = 名称/描述/绑定的对话场景（Chat，提供 LLM 服务配置）/系统提示词/工具列表。
工具列表为 JSON 数组，元素支持字符串或对象：
    ["knowledge_recall", {"name": "http", "config": {"allowed_hosts": ["api.example.com"]}}]
内置工具在 myapp/utils/chat_agent.py 注册（知识库召回 / AIHub 应用调用 / SQLLab 查询 / HTTP）。
"""
import json

from flask_appbuilder import Model
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable
# 显式导入 Chat，保证 ChatPlugin 外键 chat.id 的 metadata 注册顺序
from myapp.models.model_chat import Chat  # noqa: F401


class ChatPlugin(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'chat_plugin'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), nullable=False, unique=True, default='', comment='Agent 英文名')
    describe = Column(String(2000), nullable=False, default='', comment='Agent 描述')
    chat_id = Column(Integer, ForeignKey('chat.id'), nullable=True, comment='绑定的对话场景 id')
    chat = relationship('Chat', foreign_keys=[chat_id], lazy='selectin')
    system_prompt = Column(Text, nullable=True, default='', comment='系统提示词')
    tools = Column(Text, nullable=True, default='[]', comment='启用工具列表 JSON')
    enabled = Column(Boolean, nullable=False, default=True, comment='是否启用')
    expand = Column(Text, nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @property
    def tools_list(self):
        """解析 tools 字段为列表；非法 JSON 属于数据损坏，直接上抛。"""
        raw = json.loads(self.tools) if self.tools else []
        if not isinstance(raw, list):
            raise ValueError('chat_plugin.tools 必须是 JSON 数组')
        return raw
