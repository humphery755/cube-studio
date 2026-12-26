"""chat 知识库扩展能力开关视图方法（M9）。

官方私有知识库.md 的 7 开关中 enable_tts 已实现，本 mixin 补齐其余 6 个：
enabled_upload_file / enabled_safety_detection / enabled_ocr / enabled_search /
enabled_thinking / enable_asr。能力大多消费已建底座（asr/ocr 接 chat_media、safety 接 M6 网关、
upload/search 接入 service_config 里的对应 url），各开关独立生效；未配置所依赖后端时返回明确
错误文案（业务降级），服务调用失败记录 ERROR 并上抛（系统错误快速失败，不静默跳过）。
"""
import json
import logging

import requests


class ChatSwitchNotConfigured(Exception):
    """业务降级：开关已开但所依赖后端未配置（返回明确文案，非系统错误）。"""


class ChatSwitchServiceError(Exception):
    """系统错误：开关对应后端服务调用失败（网络/非 2xx），快速上抛。"""


def load_service_config(chat):
    """解析 chat.service_config（非法 JSON 抛 ValueError，由调用方统一处理）。"""
    return json.loads(chat.service_config) if chat.service_config else {}


class ChatSwitchMixin:
    # ---- enabled_safety_detection：输入经 service_config.safety_url 调 M6 网关扫描 ----

    def safety_scan(self, chat, text):
        """安全围栏扫描：命中或被配置缺失时返回 (status=1, 文案)；放行返回 (0, '')。

        - 开关未开：直接放行 (0, '')
        - safety_url 未配置：抛 ChatSwitchNotConfigured（业务降级，明示文案）
        - 网关调用失败：抛 ChatSwitchServiceError（系统错误，记录 ERROR 上抛）
        - 命中违规：返回 (1, '内容命中安全规则，已拦截：<规则列表>')
        """
        if not chat.enabled_safety_detection:
            return 0, ''
        config = load_service_config(chat)
        safety_url = config.get('safety_url')
        if not safety_url:
            raise ChatSwitchNotConfigured('已开启安全围栏，但未配置 service_config.safety_url（安全网关地址）')
        try:
            resp = requests.post(safety_url, json={'text': [text]}, timeout=5, verify=False)
            resp.raise_for_status()
            body = resp.json()
        except (requests.RequestException, ValueError) as e:
            logging.error('安全网关调用失败: %s', e, exc_info=True)
            raise ChatSwitchServiceError('安全网关调用失败: %s' % e) from e
        violations = [v for r in body.get('results', []) for v in r.get('violations', [])]
        if violations:
            rules = '、'.join('%s(%s)' % (v.get('scanner'), v.get('check_type')) for v in violations)
            return 1, '内容命中安全规则，已拦截：%s' % rules
        return 0, ''

    # ---- enabled_search：经 service_config.search_url 调外部搜索，拼 {{search}} 占位 ----

    def resolve_search(self, chat, query):
        """联网搜索：返回 (status, text)。status=1 表示不可用（未配置等，文案在 text）。

        开关未开 / 无结果：放行 (0, '')；search_url 未配置抛 ChatSwitchNotConfigured；
        服务调用失败抛 ChatSwitchServiceError。
        """
        if not chat.enabled_search:
            return 0, ''
        config = load_service_config(chat)
        search_url = config.get('search_url')
        if not search_url:
            raise ChatSwitchNotConfigured('已开启联网搜索，但未配置 service_config.search_url')
        try:
            resp = requests.get(search_url, params={'q': query}, timeout=5, verify=False)
            resp.raise_for_status()
            body = resp.json()
        except (requests.RequestException, ValueError) as e:
            logging.error('搜索服务调用失败: %s', e, exc_info=True)
            raise ChatSwitchServiceError('搜索服务调用失败: %s' % e) from e
        items = body.get('results') or body.get('data') or body.get('search_results') or []
        if not items:
            return 0, ''
        lines = []
        for item in items[:5]:
            title = item.get('title', '')
            url = item.get('url', '')
            snippet = item.get('snippet', '') or item.get('content', '') or ''
            lines.append('[%s](%s)\n%s' % (title, url, snippet))
        return 0, '\n\n'.join(lines)

    # ---- enabled_upload_file：上传走 service_config.upload_url ----

    def upload_destination(self, chat):
        """返回 (status, upload_url)。开关未开放行但 upload_url 为空（沿用预填默认）；
        开关已开但 service_config.upload_url 未配置抛 ChatSwitchNotConfigured（明示文案）。
        """
        if not chat.enabled_upload_file:
            return 0, ''
        config = load_service_config(chat)
        upload_url = config.get('upload_url')
        if not upload_url:
            raise ChatSwitchNotConfigured('已开启上传文件能力，但未配置 service_config.upload_url')
        return 0, upload_url

    # ---- enabled_thinking：请求带推理开启参数，响应透传 reasoning_content ----

    def enable_reasoning(self, chat, data):
        """enabled_thinking 开则请求带推理开启参数（deepseek-reasoner 类 refresh/reasoning）。"""
        if chat.enabled_thinking:
            data['enable_thinking'] = True
        return data

    def extract_reasoning(self, chat, upstream_message):
        """从上游响应 message 提取 reasoning_content（透传给前端；仅开关开启时）。"""
        if chat.enabled_thinking and isinstance(upstream_message, dict):
            return upstream_message.get('reasoning_content', '') or ''
        return ''

    # ---- enable_asr / enabled_ocr：接线既有 chat_media 能力（开关控入口）----

    def media_entry_message(self, chat, kind):
        """开关关闭时对媒体输入给出明示入口文案（业务降级）。kind: 'asr' / 'ocr'。"""
        if kind == 'asr' and not chat.enable_asr:
            return '已关闭语音识别（enable_asr），无法处理音频输入'
        if kind == 'ocr' and not chat.enabled_ocr:
            return '已关闭图片识别（enabled_ocr），无法处理图片输入'
        return ''