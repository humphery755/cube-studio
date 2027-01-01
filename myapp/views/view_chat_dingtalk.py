"""钉钉机器人对话入口（WP-J3：DOC-34，官方文档 特殊接口详情/06-智能体与对话 §钉钉机器人）。

路由：GET/POST /dingtalk/chatgpt/<chat_name>
  - 请求头 timestamp + sign：标准 HMAC-SHA256 验签（im_crypto.verify_dingtalk_signature）；
  - 请求体：钉钉机器人回调 JSON（text 消息携带 text.content 与 sessionWebhook）；
  - 响应：立即返回空 200（钉钉协议要求），后台线程调用平台既有 Chat 场景链后
    通过回调自带的 sessionWebhook 发送 markdown 回复。
配置：DINGTALK_APP_SECRET（conf.get / 环境变量），缺失显式返回 503 错误。
"""
import logging
import threading

import requests

from flask import Response, jsonify, request
from flask_appbuilder import expose

from myapp import app, appbuilder
from myapp.utils import im_chat
from myapp.utils.im_chat import IMChatError
from myapp.utils.im_crypto import (
    IMBadRequest, IMConfigError, IMServiceError,
    get_dingtalk_conf, verify_dingtalk_signature,
)
from myapp.views.base import BaseMyappView

LOG = logging.getLogger(__name__)
DINGTALK_TIMEOUT = 10


def extract_dingtalk_text(payload):
    """从钉钉回调 JSON 中提取用户文本（仅支持 text 消息，其它类型显式报错）。"""
    if not isinstance(payload, dict):
        raise IMBadRequest('钉钉回调请求体必须是 JSON 对象')
    msg_type = payload.get('msgtype', '')
    if msg_type != 'text':
        raise IMBadRequest('暂不支持的钉钉消息类型: %s' % (msg_type or '未知'))
    text = ((payload.get('text') or {}).get('content') or '').strip()
    if not text:
        raise IMBadRequest('钉钉文本消息内容为空')
    return text


def send_dingtalk_reply(session_webhook, content):
    """通过钉钉回调 sessionWebhook 发送 markdown 回复；失败按系统错误上抛。"""
    if not session_webhook:
        raise IMServiceError('钉钉回调缺少 sessionWebhook，无法发送回复')
    payload = {
        'msgtype': 'markdown',
        'markdown': {'title': '智能助手', 'text': str(content)},
    }
    try:
        resp = requests.post(session_webhook, json=payload, timeout=DINGTALK_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        LOG.error('钉钉 sessionWebhook 回复失败: %s', e, exc_info=True)
        raise IMServiceError('钉钉回复发送失败: %s' % e) from e
    if data.get('errcode', 0) != 0:
        raise IMServiceError('钉钉返回错误: %s %s' % (data.get('errcode'), data.get('errmsg', '')))
    return data


def process_dingtalk_message(chat_name, payload):
    """处理一条钉钉消息：调用 Chat 场景并回复到 sessionWebhook，返回回复文本。"""
    text = extract_dingtalk_text(payload)
    sender = payload.get('senderStaffId') or payload.get('senderNick') or 'unknown'
    conversation = payload.get('conversationId') or sender
    session_id = 'dingtalk-%s-%s' % (conversation, sender)
    result = im_chat.ask_chat(chat_name, text, username='dingtalk:%s' % sender, session_id=session_id)
    if result['status'] != 0:
        im_chat.log_chat_failure('dingtalk', chat_name, result)
    spec = im_chat.build_reply_spec(result)
    content = spec.get('content') if spec.get('type') == 'text' else ''
    if not content:
        content = result.get('text') or '对话失败'
    send_dingtalk_reply(payload.get('sessionWebhook'), content)
    return content


def _background_process(chat_name, payload):
    """后台线程入口：推入 Flask 应用上下文后处理，异常记 ERROR（协议已返回 200 无调用方）。"""
    try:
        with app.app_context():
            process_dingtalk_message(chat_name, payload)
    except Exception as e:
        LOG.error('钉钉机器人消息处理失败（chat=%s）: %s', chat_name, e, exc_info=True)


def dispatch(chat_name, payload):
    """异步分发：钉钉要求 3 秒内返回，消息处理放后台线程。"""
    thread = threading.Thread(target=_background_process, args=(chat_name, payload), daemon=True)
    thread.start()
    return thread


class DingTalkBot(BaseMyappView):
    route_base = '/dingtalk'

    @expose('/chatgpt/<string:chat_name>', methods=['GET', 'POST'])
    def chatgpt(self, chat_name):
        try:
            cfg = get_dingtalk_conf()
            timestamp = request.headers.get('timestamp', '')
            sign = request.headers.get('sign', '')
            if not verify_dingtalk_signature(timestamp, sign, cfg['app_secret']):
                return Response('invalid signature', status=401, mimetype='text/plain')
            if request.method == 'GET':
                return jsonify({'status': 0, 'message': 'success'})
            payload = request.get_json(silent=True, force=True)
            if not isinstance(payload, dict):
                raise IMBadRequest('钉钉回调请求体必须是 JSON 对象')
            # 先校验消息格式再返回 200，避免消费请求体失败后丢失报错
            extract_dingtalk_text(payload)
            dispatch(chat_name, payload)
            return jsonify({'status': 0, 'message': 'success'})
        except IMConfigError as e:
            LOG.error('钉钉机器人配置缺失: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 503
        except IMBadRequest as e:
            return jsonify({'status': 1, 'message': str(e)}), 400
        except IMChatError as e:
            return jsonify({'status': 1, 'message': str(e)}), 502


appbuilder.add_view_no_menu(DingTalkBot)
