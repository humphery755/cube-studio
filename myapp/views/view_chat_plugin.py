"""Agent 配置（chat-plugin）管理视图（WP-J3：10-遗留问题处理记录 §3-2）。

REST 路由：/chat_plugin_modelview/api/（FAB ModelRestApi CRUD，对应菜单「Agent配置」）
测试端点：POST /chat_plugin_modelview/api/invoke/<int:plugin_id>，body {"query": "..."}
  - 保存前校验 tools JSON（工具名必须已在内置注册表）与 chat_id 指向存在的对话场景；
  - invoke 走 chat_agent.run_agent（OpenAI 兼容工具调用循环）；错误显式返回 JSON 错误码。
"""
import json
import logging
import re
from types import SimpleNamespace

from flask import request
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _
from wtforms import StringField
from wtforms.validators import DataRequired

from myapp import appbuilder, db
from myapp.forms import MyBS3TextAreaFieldWidget
from myapp.models.model_chat import Chat
from myapp.models.model_chat_plugin import ChatPlugin
from myapp.utils import chat_agent
from myapp.views.baseApi import MyappModelRestApi
from myapp.views.baseSQLA import MyappSQLAInterface as SQLAInterface

LOG = logging.getLogger(__name__)
AGENT_NAME_PATTERN = re.compile(r'^[a-zA-Z][a-zA-Z0-9_\-]*$')


def _normalize_json_text(value, field_name, expect_type):
    """把 REST 传入的 JSON 字符串或对象统一为 JSON 文本并校验类型。"""
    if value is None:
        return '[]' if expect_type is list else '{}'
    if isinstance(value, str):
        try:
            parsed = json.loads(value) if value.strip() else ([] if expect_type is list else {})
        except ValueError as e:
            raise ValueError('%s 不是合法 JSON: %s' % (field_name, e)) from e
    else:
        parsed = value
    if not isinstance(parsed, expect_type):
        raise ValueError('%s 必须是 JSON %s' % (field_name, '数组' if expect_type is list else '对象'))
    return json.dumps(parsed, ensure_ascii=False)


def _validate_plugin_payload(req_json, is_update=False):
    """校验并归一化 Agent 配置请求体（name/tools/chat_id/expand）。"""
    if not isinstance(req_json, dict):
        raise ValueError('请求体必须是 JSON 对象')
    name = req_json.get('name')
    if name is not None:
        name = str(name).strip()
        if not name:
            raise ValueError('name 不能为空')
        if not AGENT_NAME_PATTERN.match(name):
            raise ValueError('name 只允许字母、数字、下划线、中划线，且以字母开头')
        req_json['name'] = name
    if not is_update and req_json.get('describe') is None:
        req_json['describe'] = ''
    tools_raw = req_json.get('tools')
    if tools_raw is not None:
        tools_text = _normalize_json_text(tools_raw, 'tools', list)
        # 工具名必须是内置注册表中的工具，且不能重复；配置非法立即拒绝保存
        try:
            chat_agent.resolve_tools(SimpleNamespace(tools=tools_text))
        except chat_agent.AgentConfigError as e:
            raise ValueError(str(e)) from e
        req_json['tools'] = tools_text
    if req_json.get('expand') is not None:
        req_json['expand'] = _normalize_json_text(req_json.get('expand'), 'expand', dict)
    if 'chat_id' in req_json:
        chat_id = req_json.get('chat_id')
        if chat_id in (None, ''):
            req_json['chat_id'] = None
        else:
            try:
                chat_id_int = int(chat_id)
            except (TypeError, ValueError) as e:
                raise ValueError('chat_id 必须是整数') from e
            if db.session.query(Chat.id).filter_by(id=chat_id_int).first() is None:
                raise ValueError('对话场景 chat_id=%s 不存在' % chat_id_int)
            req_json['chat_id'] = chat_id_int
    if 'enabled' in req_json and isinstance(req_json['enabled'], str):
        req_json['enabled'] = req_json['enabled'].strip().lower() in ('1', 'true', 'yes', 'on')
    return req_json


class Chat_Plugin_View_Api(MyappModelRestApi):
    datamodel = SQLAInterface(ChatPlugin)
    route_base = '/chat_plugin_modelview/api'
    label_title = _('Agent配置')
    page_size = 100
    list_columns = ['id', 'name', 'describe', 'chat_id', 'system_prompt', 'tools', 'enabled', 'expand',
                    'created_on', 'changed_on']
    add_columns = ['name', 'describe', 'chat_id', 'system_prompt', 'tools', 'enabled', 'expand']
    edit_columns = add_columns
    show_columns = list_columns
    search_columns = ['name', 'describe']
    order_columns = ['id', 'name']
    base_order = ('id', 'desc')

    add_form_extra_fields = {
        'name': StringField(
            label=_('名称'),
            description=_('Agent 英文名（字母开头，字母/数字/下划线/中划线）'),
            validators=[DataRequired()],
        ),
        'describe': StringField(label=_('描述'), description=_('Agent 用途描述')),
        'system_prompt': StringField(
            label=_('系统提示词'),
            widget=MyBS3TextAreaFieldWidget(rows=5),
            description=_('Agent 系统提示词（可留空）'),
        ),
        'tools': StringField(
            label=_('工具列表'),
            default='[]',
            widget=MyBS3TextAreaFieldWidget(rows=5, is_json=True),
            description=_('JSON 数组，可选工具：knowledge_recall / aihub_call / sqllab_query / http'),
        ),
        'expand': StringField(
            label=_('扩展'),
            default='{}',
            widget=MyBS3TextAreaFieldWidget(rows=3, is_json=True),
        ),
    }
    edit_form_extra_fields = add_form_extra_fields
    add_fieldsets = [
        (_('基础配置'), {'fields': ['name', 'describe', 'chat_id', 'enabled'], 'expanded': True}),
        (_('提示词与工具'), {'fields': ['system_prompt', 'tools', 'expand'], 'expanded': True}),
    ]
    edit_fieldsets = add_fieldsets

    def pre_add_req(self, req_json=None, *args, **kwargs):
        return _validate_plugin_payload(req_json)

    def pre_update_req(self, req_json=None, *args, **kwargs):
        return _validate_plugin_payload(req_json, is_update=True)

    @expose_api(description='测试 Agent 调用', url='/invoke/<int:plugin_id>', methods=['POST'])
    def invoke(self, plugin_id):
        plugin = db.session.query(ChatPlugin).filter_by(id=plugin_id).first()
        if plugin is None:
            return self.response(404, status=1, message='Agent 配置不存在: %s' % plugin_id)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return self.response(400, status=1, message='请求体必须是 JSON 对象')
        message = str(data.get('query') or data.get('message') or '').strip()
        if not message:
            return self.response(400, status=1, message='缺少参数 query')
        max_steps = data.get('max_steps', chat_agent.DEFAULT_MAX_STEPS)
        try:
            max_steps = int(max_steps)
            if max_steps < 1:
                raise ValueError
        except (TypeError, ValueError):
            return self.response(400, status=1, message='max_steps 必须为正整数')
        try:
            answer = chat_agent.run_agent(plugin, message, max_steps=max_steps)
        except chat_agent.AgentNotConfigured as e:
            return self.response(503, status=1, message=str(e))
        except (chat_agent.AgentConfigError, chat_agent.AgentToolError, chat_agent.AgentMaxStepsError) as e:
            return self.response(400, status=1, message=str(e))
        except chat_agent.AgentLLMError as e:
            LOG.error('Agent %s 调用 LLM 失败: %s', plugin.name, e, exc_info=True)
            return self.response(502, status=1, message=str(e))
        return self.response(200, status=0, message='success', result={'text': answer})


appbuilder.add_api(Chat_Plugin_View_Api)
