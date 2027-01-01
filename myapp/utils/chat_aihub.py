"""对话「aihub 接口模式」：把 chat 场景的 service_config 翻译为 aihub 同步推理请求。

config（见 view_chat 中 aihub 接口类型帮助文本）：
    {
        "url": "aihub应用请求地址",
        "data": {"prompt": "$text"},     # 变量占位符：$text/$image/$audio/$video
        "output": "text",                # 输出类型：text/markdown/image/audio/video
        "req_num": 1,                    # 请求次数，文生图可设 4
        "stream": "true"
    }
复用平台既有 chat 流式响应协议（"TQJXQKT0POF6P4D:" + JSON + 两个换行）。
"""
import json
import logging
import urllib.parse

import requests
from flask import Response, stream_with_context

LOG = logging.getLogger(__name__)

AIHUB_CONNECT_TIMEOUT = 10
AIHUB_READ_TIMEOUT = 300
SSE_TOKEN = 'TQJXQKT0POF6P4D:'
ALLOWED_OUTPUTS = ('text', 'markdown', 'image', 'audio', 'video')
INLINE_OUTPUTS = ('image', 'audio', 'video')
VARIABLE_SOURCES = ('$text', '$image', '$audio', '$video')


class AihubChatError(ValueError):
    """aihub 接口模式配置/输入错误（业务错误，向调用方返回明确文案）"""


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def parse_config(service_config):
    """解析并校验 service_config，返回 {url, data, output, req_num, stream}。"""
    if isinstance(service_config, dict):
        raw = service_config
    else:
        try:
            raw = json.loads(service_config or '{}')
        except (TypeError, ValueError) as e:
            raise AihubChatError('service_config 非法 JSON: %s' % e)
    if not isinstance(raw, dict):
        raise AihubChatError('service_config 必须是 JSON 对象')
    url = str(raw.get('url', '') or '').strip()
    if not url:
        raise AihubChatError('aihub 接口模式缺少 url')
    data = raw.get('data', {})
    if not isinstance(data, dict):
        raise AihubChatError('service_config.data 必须是对象')
    output = str(raw.get('output', 'text') or 'text').strip().lower()
    if output not in ALLOWED_OUTPUTS:
        raise AihubChatError('不支持的 output 类型: %s（支持 %s）' % (output, ','.join(ALLOWED_OUTPUTS)))
    raw_req = raw.get('req_num', 1)
    if raw_req in (None, ''):
        raw_req = 1
    try:
        req_num = int(raw_req)
    except (TypeError, ValueError):
        raise AihubChatError('req_num 必须为正整数: %r' % raw.get('req_num'))
    if req_num <= 0:
        raise AihubChatError('req_num 必须为正整数: %r' % raw.get('req_num'))
    return {
        'url': url,
        'data': data,
        'output': output,
        'req_num': req_num,
        'stream': _as_bool(raw.get('stream', False)),
    }


def build_payload(data_map, text='', image=None, audio=None, video=None):
    """按 data 配置组装推理请求体：$text/$image/$audio/$video 替换为用户输入。"""
    sources = {'$text': text, '$image': image, '$audio': audio, '$video': video}
    payload = {}
    for key, value in data_map.items():
        token = str(value).strip() if isinstance(value, str) else value
        if isinstance(token, str) and token.startswith('$'):
            if token not in sources:
                raise AihubChatError('未知输入变量: %s（支持 %s）' % (token, ','.join(VARIABLE_SOURCES)))
            actual = sources[token]
            if actual not in (None, ''):
                payload[key] = actual
        else:
            payload[key] = value
    if not payload:
        raise AihubChatError('aihub 接口 data 未匹配到任何输入内容（检查 $text/$image/$audio/$video 配置）')
    return payload


def normalize_result(result, output, base_url):
    """把 aihub 应用返回的 result 归一化为 chat 结果项（text 合并 / 媒体转绝对地址）。"""
    items = result if isinstance(result, list) else [result]
    if output in ('text', 'markdown'):
        texts = [str(item.get('text', '')) for item in items
                 if isinstance(item, dict) and item.get('text') not in (None, '')]
        if not texts:
            raise AihubChatError('aihub 应用未返回 text 类型结果')
        return [{'text': '\n'.join(texts)}]
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            continue
        value = item.get(output)
        if value in (None, ''):
            continue
        value = str(value)
        if not value.startswith(('http://', 'https://')):
            value = urllib.parse.urljoin(base_url, value)
        normalized.append({output: value})
    if not normalized:
        raise AihubChatError('aihub 应用未返回 %s 类型结果' % output)
    return normalized


def request_once(url, payload, output):
    """调用一次 aihub 同步推理接口，返回 (status, 结果项列表或错误消息)。"""
    try:
        response = requests.post(url, json=payload, timeout=(AIHUB_CONNECT_TIMEOUT, AIHUB_READ_TIMEOUT), verify=False)
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
        LOG.error('aihub 接口模式请求失败 %s: %s', url, e)
        return 1, 'aihub 应用访问失败: %s' % e
    if response.status_code != 200:
        return 1, '请求 %s 失败：HTTP %s' % (url, response.status_code)
    try:
        body = response.json()
    except ValueError:
        return 1, 'aihub 应用返回非 JSON 响应（HTTP %s）' % response.status_code
    if not isinstance(body, dict):
        return 1, 'aihub 应用返回格式错误'
    if body.get('status') not in (0, None):
        return 1, str(body.get('message') or 'aihub 应用返回错误')
    try:
        return 0, normalize_result(body.get('result', []), output, url)
    except AihubChatError as e:
        return 1, str(e)


def _sse_response(result_items):
    def generate():
        total = len(result_items)
        for index, item in enumerate(result_items):
            chunk = {
                'message': 'success',
                'status': 0,
                'finish': index == total - 1,
                'result': [item],
            }
            yield SSE_TOKEN + json.dumps(chunk, ensure_ascii=False) + '\n\n'

    response = Response(stream_with_context(generate()), mimetype='text/event-stream')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Connection'] = 'keep-alive'
    return response


def aihub_chat(chat, search_text='', search_image=None, search_audio=None, search_video=None):
    """对话 aihub 接口模式入口：返回 (status, payload)。

    status=0 时 payload 为 chat 响应 dict（非流式）或 SSE Response（流式）；
    status=1 时 payload 为错误文案（配置错误/应用不可达/应用返回失败）。
    """
    try:
        config = parse_config(chat.service_config)
        payload = build_payload(config['data'], text=search_text, image=search_image,
                                audio=search_audio, video=search_video)
    except AihubChatError as e:
        return 1, '对话 aihub 接口配置错误: %s' % e

    all_results = []
    for _ in range(config['req_num']):
        status, result = request_once(config['url'], payload, config['output'])
        if status:
            return 1, result
        all_results.extend(result)

    if config['stream']:
        return 0, _sse_response(all_results)
    return 0, {'status': 0, 'finish': True, 'message': 'success', 'result': all_results}
