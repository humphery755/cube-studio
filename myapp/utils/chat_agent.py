"""Agent 工具调用循环（WP-J3：Agent 配置 chat-plugin，10-遗留问题处理记录 §3-2）。

选型分析：
  - LangChain（MIT）提供完整的 Agent 框架，但依赖 pydantic/langchain-core 等重型包，
    与本仓库 SQLAlchemy 1.4 栈共存时升级面大，且其工具调用本质上仍产出 OpenAI 兼容
    `tools` / `tool_calls` 协议；
  - 平台所有对话场景（view_chat）已统一走 OpenAI 兼容的 /chat/completions 协议
    （DeepSeek/Qwen/vLLM/OpenAI 均支持 function calling）。
因此选定 **OpenAI 兼容 function-calling 协议**：复用 view_chat 的 LLM 地址/鉴权获取逻辑
与 requests 请求通道，不引入 LangChain 运行时依赖（可选依赖无需安装），工具循环本身只有
消息拼装 + 分发，属平台胶水。未配置 LLM 时显式抛 AgentNotConfigured（铁律 11）；
工具调用失败/超过最大步数显式抛错，不静默降级。
"""
import json
import logging
from urllib.parse import urlparse

import requests

from myapp import conf

LOG = logging.getLogger(__name__)

LLM_CONNECT_TIMEOUT = 10
LLM_READ_TIMEOUT = 300
DEFAULT_MAX_STEPS = 5
DEFAULT_TOOL_TIMEOUT = 30
MAX_TOOL_OUTPUT_CHARS = 8000


class AgentError(Exception):
    """Agent 领域错误基类。"""


class AgentConfigError(AgentError):
    """Agent 配置错误（工具名未知/重复、tools JSON 非法等）。"""


class AgentNotConfigured(AgentError):
    """Agent 或 LLM 未配置（显式报错，不降级）。"""


class AgentToolError(AgentError):
    """工具执行失败（参数/配置/外部调用错误）。"""


class AgentLLMError(AgentError):
    """LLM 请求失败（系统错误，快速失败）。"""


class AgentMaxStepsError(AgentError):
    """工具调用步数超过上限，避免无限循环。"""


# ---------------- 内置工具实现 ----------------

def _tool_knowledge_recall(args, config, ctx):
    """知识库召回：按 Chat 场景 knowledge 配置直接调用 recall_url（协议与 view_chat 一致）。"""
    chat = ctx.get('chat')
    if chat is None:
        raise AgentToolError('knowledge_recall 需要 Agent 绑定对话场景')
    query = str(args.get('query') or args.get('text') or '').strip()
    if not query:
        raise AgentToolError('knowledge_recall 缺少参数 query')
    raw_knowledge = chat.knowledge or ''
    if not raw_knowledge.strip():
        raise AgentToolError('对话场景未配置知识库（chat.knowledge 为空）')
    try:
        knowledge_config = json.loads(raw_knowledge)
    except ValueError:
        # 纯文本先验知识（view_chat 支持直接填写字符串）
        return raw_knowledge
    if not isinstance(knowledge_config, dict):
        raise AgentToolError('chat.knowledge 配置格式非法')
    recall_url = knowledge_config.get('recall_url')
    if not recall_url:
        content = knowledge_config.get('content')
        if not content:
            raise AgentToolError('对话场景知识库未配置 recall_url')
        return str(content)
    try:
        resp = requests.post(recall_url, json={
            'knowledge_base_id': getattr(chat, 'name', ''),
            'question': query,
            'history': [],
        }, headers={'Content-Type': 'application/json', 'Accept': 'application/json'}, timeout=5)
        resp.raise_for_status()
        body = resp.json()
    except (requests.RequestException, ValueError) as e:
        LOG.error('knowledge_recall 调用失败 url=%s: %s', recall_url, e, exc_info=True)
        raise AgentToolError('知识库召回失败: %s' % e) from e
    if not isinstance(body, dict):
        raise AgentToolError('知识库召回响应格式异常')
    if 'result' in body:
        items = body.get('result') or []
    else:
        items = body.get('source_documents') or []
    lines = []
    for item in items[:3]:
        if isinstance(item, dict):
            lines.append(str(item.get('context', '')))
        else:
            lines.append(str(item))
    return '\n\n'.join(line for line in lines if line)


def _tool_aihub_call(args, config, ctx):
    """AIHub 应用调用：POST 到配置的应用推理地址，变量映射复用 chat_aihub.build_payload。"""
    url = str(args.get('url') or config.get('url') or '').strip()
    if not url:
        raise AgentToolError('aihub_call 未配置应用地址 url')
    text = args.get('prompt') or args.get('text') or args.get('input') or ''
    if not str(text).strip():
        raise AgentToolError('aihub_call 缺少参数 prompt')
    data_map = config.get('data') or {'prompt': '$text'}
    if not isinstance(data_map, dict):
        raise AgentToolError('aihub_call 配置 data 必须是对象')
    from myapp.utils.chat_aihub import build_payload
    payload = build_payload(data_map, text=str(text))
    headers = config.get('headers') or {}
    timeout = int(config.get('timeout') or DEFAULT_TOOL_TIMEOUT)
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as e:
        LOG.error('aihub_call 调用失败 url=%s: %s', url, e, exc_info=True)
        raise AgentToolError('AIHub 应用调用失败: %s' % e) from e


def _tool_sqllab_query(args, config, ctx):
    """SQLLab 查询：复用 myapp.utils.sqllab.query_exec.execute_query 统一执行入口。"""
    sql = str(args.get('sql') or '').strip()
    engine = args.get('engine') or config.get('engine')
    engine_uri = args.get('engine_uri') or config.get('engine_uri')
    if not sql:
        raise AgentToolError('sqllab_query 缺少参数 sql')
    if not engine or not engine_uri:
        raise AgentToolError('sqllab_query 未配置引擎 engine 或连接串 engine_uri')
    from myapp.utils.sqllab.query_exec import execute_query
    try:
        df = execute_query(engine, engine_uri, sql)
    except Exception as e:
        LOG.error('sqllab_query 执行失败 engine=%s: %s', engine, e, exc_info=True)
        raise AgentToolError('SQLLab 查询失败: %s' % e) from e
    max_rows = int(config.get('max_rows') or 50)
    records = json.loads(df.head(max_rows).to_json(orient='records', force_ascii=False, date_format='iso'))
    return {'columns': list(df.columns), 'rows': records}


def _tool_http(args, config, ctx):
    """通用 HTTP 工具：受 allowed_hosts（或配置 url 的 host）约束，防 SSRF 任意访问。"""
    base_url = str(config.get('url') or '').strip()
    url = str(args.get('url') or base_url).strip()
    if not url:
        raise AgentToolError('http 工具未配置 url')
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise AgentToolError('http 工具只支持 http/https 绝对地址: %s' % url)
    allowed_hosts = config.get('allowed_hosts')
    if allowed_hosts is not None:
        if not isinstance(allowed_hosts, (list, tuple)) or parsed.hostname not in allowed_hosts:
            raise AgentToolError('http 工具目标域名 %s 不在 allowed_hosts 白名单' % parsed.hostname)
    elif base_url:
        if parsed.hostname != urlparse(base_url).hostname:
            raise AgentToolError('http 工具目标域名 %s 与配置 url 域名不一致' % parsed.hostname)
    else:
        raise AgentToolError('http 工具必须配置 allowed_hosts 或 url')
    method = str(args.get('method') or 'GET').upper()
    headers = args.get('headers') or {}
    timeout = int(config.get('timeout') or DEFAULT_TOOL_TIMEOUT)
    max_chars = int(config.get('max_chars') or MAX_TOOL_OUTPUT_CHARS)
    try:
        if method == 'GET':
            resp = requests.get(url, headers=headers, params=args.get('params') or {}, timeout=timeout)
        elif method == 'POST':
            resp = requests.post(url, headers=headers, json=args.get('body') or args.get('json') or {},
                                 timeout=timeout)
        else:
            raise AgentToolError('http 工具仅支持 GET/POST，收到: %s' % method)
        resp.raise_for_status()
    except requests.RequestException as e:
        LOG.error('http 工具调用失败 url=%s: %s', url, e, exc_info=True)
        raise AgentToolError('HTTP 工具调用失败: %s' % e) from e
    return {'status_code': resp.status_code, 'body': resp.text[:max_chars]}


TOOL_REGISTRY = {
    'knowledge_recall': {
        'description': '从对话场景绑定的私有知识库召回与问题相关的文档片段',
        'parameters': {
            'type': 'object',
            'properties': {'query': {'type': 'string', 'description': '检索问题'}},
            'required': ['query'],
        },
        'handler': _tool_knowledge_recall,
    },
    'aihub_call': {
        'description': '调用 AIHub 应用推理接口（配置 url 与 data 变量映射）',
        'parameters': {
            'type': 'object',
            'properties': {'prompt': {'type': 'string', 'description': '传给应用的文本输入'}},
            'required': ['prompt'],
        },
        'handler': _tool_aihub_call,
    },
    'sqllab_query': {
        'description': '在 SQLLab 已配置的数据源上执行 SQL 查询',
        'parameters': {
            'type': 'object',
            'properties': {'sql': {'type': 'string', 'description': 'SQL 语句'}},
            'required': ['sql'],
        },
        'handler': _tool_sqllab_query,
    },
    'http': {
        'description': '向白名单内的 HTTP 服务发起 GET/POST 请求',
        'parameters': {
            'type': 'object',
            'properties': {
                'url': {'type': 'string', 'description': '请求地址（缺省用工具配置 url）'},
                'method': {'type': 'string', 'enum': ['GET', 'POST']},
                'headers': {'type': 'object'},
                'params': {'type': 'object'},
                'body': {'type': 'object'},
            },
        },
        'handler': _tool_http,
    },
}


def tool_schema(name):
    """返回 OpenAI function-calling 格式的工具描述。"""
    spec = TOOL_REGISTRY[name]
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': spec['description'],
            'parameters': spec['parameters'],
        },
    }


def resolve_tools(plugin):
    """解析 plugin.tools 配置，返回 {name: (schema, config)}；未知/重复工具显式报错。"""
    raw = plugin.tools
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError as e:
            raise AgentConfigError('chat_plugin.tools 不是合法 JSON: %s' % e) from e
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise AgentConfigError('chat_plugin.tools 必须是 JSON 数组')
    resolved = {}
    for entry in raw:
        if isinstance(entry, str):
            name, config = entry, {}
        elif isinstance(entry, dict):
            name = entry.get('name')
            config = entry.get('config')
            if config is None:
                config = {k: v for k, v in entry.items() if k != 'name'}
        else:
            raise AgentConfigError('chat_plugin.tools 元素格式非法: %r' % (entry,))
        if not name or not isinstance(name, str):
            raise AgentConfigError('chat_plugin.tools 元素缺少 name')
        if name not in TOOL_REGISTRY:
            raise AgentConfigError('未知工具: %s（支持 %s）' % (name, ','.join(sorted(TOOL_REGISTRY))))
        if name in resolved:
            raise AgentConfigError('工具重复配置: %s' % name)
        if not isinstance(config, dict):
            raise AgentConfigError('工具 %s 的 config 必须是对象' % name)
        resolved[name] = (tool_schema(name), config)
    return resolved


def resolve_llm(plugin):
    """解析 Agent 绑定的 LLM：复用 view_chat.get_llm_url_header；未配置显式报错。"""
    chat = getattr(plugin, 'chat', None)
    if chat is None:
        raise AgentNotConfigured('Agent %s 未绑定对话场景（chat_id 为空）' % getattr(plugin, 'name', ''))
    try:
        service_config = json.loads(chat.service_config or '{}')
    except (TypeError, ValueError) as e:
        raise AgentNotConfigured('对话场景 service_config 不是合法 JSON: %s' % e) from e
    if not isinstance(service_config, dict):
        raise AgentNotConfigured('对话场景 service_config 必须是 JSON 对象')
    llm_url = service_config.get('llm_url') or conf.get('CHATGPT_CHAT_URL')
    if not llm_url:
        raise AgentNotConfigured(
            '未配置 LLM：请在对话场景 service_config.llm_url 或 CHATGPT_CHAT_URL 配置模型服务地址')
    llm_data = service_config.get('llm_data') or {}
    if not isinstance(llm_data, dict):
        raise AgentNotConfigured('对话场景 service_config.llm_data 必须是对象')
    model = service_config.get('model') or llm_data.get('model') or \
        (conf.get('CHATGPT_ARGS') or {}).get('model')
    if not model:
        raise AgentNotConfigured(
            '未配置 LLM 模型名称：请设置 service_config.model / llm_data.model / CHATGPT_ARGS.model')
    from myapp.views.view_chat import Chat_View_Base
    url, headers, _token = Chat_View_Base().get_llm_url_header(chat, stream=False)
    llm_options = {}
    for key in ('temperature', 'top_p', 'max_tokens', 'stop', 'presence_penalty', 'frequency_penalty'):
        if key in service_config:
            llm_options[key] = service_config[key]
    return url, headers, model, llm_data, llm_options


def call_llm(url, headers, data):
    """调用 OpenAI 兼容 /chat/completions，返回 choices[0].message（失败显式抛 AgentLLMError）。"""
    try:
        resp = requests.post(url, headers=headers, json=data,
                             timeout=(LLM_CONNECT_TIMEOUT, LLM_READ_TIMEOUT))
    except requests.RequestException as e:
        LOG.error('Agent LLM 请求失败 url=%s: %s', url, e, exc_info=True)
        raise AgentLLMError('LLM 请求失败: %s' % e) from e
    if resp.status_code not in (200, 201):
        raise AgentLLMError('LLM 返回 HTTP %s: %s' % (resp.status_code, resp.text[:300]))
    try:
        payload = resp.json()
    except ValueError as e:
        raise AgentLLMError('LLM 响应不是合法 JSON: %s' % e) from e
    choices = payload.get('choices') or []
    if not choices:
        raise AgentLLMError('LLM 响应缺少 choices')
    message = choices[0].get('message')
    if not isinstance(message, dict):
        raise AgentLLMError('LLM 响应缺少 message')
    return message


def _parse_tool_arguments(raw_arguments):
    if isinstance(raw_arguments, dict):
        return raw_arguments
    if not raw_arguments:
        return {}
    try:
        args = json.loads(raw_arguments)
    except (TypeError, ValueError) as e:
        raise AgentToolError('工具调用参数不是合法 JSON: %s' % e) from e
    if not isinstance(args, dict):
        raise AgentToolError('工具调用参数必须是 JSON 对象')
    return args


def _execute_tool_call(call, resolved_tools, ctx):
    """执行单个 tool_call，返回 (tool_call_id, 内容字符串)。"""
    call_id = call.get('id')
    func = call.get('function') or {}
    name = func.get('name')
    entry = resolved_tools.get(name)
    if entry is None:
        raise AgentConfigError('LLM 调用了未启用的工具: %s' % name)
    schema, config = entry
    args = _parse_tool_arguments(func.get('arguments'))
    handler = TOOL_REGISTRY[schema['function']['name']]['handler']
    result = handler(args, config, ctx)
    if isinstance(result, str):
        content = result
    else:
        content = json.dumps(result, ensure_ascii=False, default=str)
    return call_id, content


def run_agent(plugin, message, max_steps=DEFAULT_MAX_STEPS):
    """执行 Agent 对话：LLM ↔ 工具循环，返回最终文本回复。"""
    if plugin is None:
        raise AgentConfigError('Agent 配置不存在')
    if not getattr(plugin, 'enabled', True):
        raise AgentConfigError('Agent %s 已停用' % getattr(plugin, 'name', ''))
    text = str(message or '').strip()
    if not text:
        raise AgentConfigError('用户消息不能为空')
    url, headers, model, llm_data, llm_options = resolve_llm(plugin)
    resolved_tools = resolve_tools(plugin)
    tools_param = [schema for schema, _config in resolved_tools.values()]
    system_prompt = (getattr(plugin, 'system_prompt', '') or '').strip()
    messages = []
    if system_prompt:
        messages.append({'role': 'system', 'content': system_prompt})
    messages.append({'role': 'user', 'content': text})
    ctx = {'plugin': plugin, 'chat': getattr(plugin, 'chat', None)}
    for _step in range(max_steps):
        data = {'model': model, 'messages': messages, 'stream': False}
        data.update(llm_options)
        data.update(llm_data)
        data['model'] = model
        data['messages'] = messages
        data['stream'] = False
        if tools_param:
            data['tools'] = tools_param
            data['tool_choice'] = 'auto'
        assistant = call_llm(url, headers, data)
        tool_calls = assistant.get('tool_calls') or []
        if not tool_calls:
            return str(assistant.get('content') or '')
        messages.append({
            'role': 'assistant',
            'content': assistant.get('content') or '',
            'tool_calls': tool_calls,
        })
        for call in tool_calls:
            call_id, content = _execute_tool_call(call, resolved_tools, ctx)
            messages.append({'role': 'tool', 'tool_call_id': call_id, 'content': content})
    raise AgentMaxStepsError('Agent 工具调用超过最大步数 %s' % max_steps)
