"""企业微信机器人对话入口（WP-J3：DOC-34，官方文档 特殊接口详情/06-智能体与对话 §企业微信）。

路由：GET/POST /wework/chatgpt/<chat_name>
  - GET：URL 有效性验证（msg_signature/timestamp/nonce/echostr，WXBizMsgCrypt 验签并解密 echostr）；
  - POST：企业微信加密 XML 消息 → 解密（wechatpy.enterprise.crypto）→ 平台 Chat 场景链 →
    加密 XML 被动回复（Markdown 文本，支持 text/image/voice/video 回复规格）。
配置：WEWORK_TOKEN / WEWORK_ENCODING_AES_KEY / WEWORK_CORPID（conf.get / 环境变量），缺失显式报错。
"""
import logging
import time

from flask import Response, jsonify, request
from flask_appbuilder import expose
from wechatpy.enterprise import parse_message
from wechatpy.utils import random_string

from myapp import appbuilder
from myapp.utils import im_chat
from myapp.utils.im_chat import IMChatError
from myapp.utils.im_crypto import (
    IMBadRequest, IMConfigError, IMError, IMSignatureError,
    build_wework_crypto, decrypt_wework_message, encrypt_wework_message,
    get_wework_conf, verify_wework_url,
)
from myapp.views.base import BaseMyappView

LOG = logging.getLogger(__name__)


def parse_enterprise_xml(xml_text):
    """解析企业微信明文 XML 为 wechatpy 消息对象。"""
    if not xml_text or not str(xml_text).strip():
        raise IMBadRequest('企业微信回调报文为空')
    try:
        message = parse_message(xml_text)
    except Exception as e:
        raise IMBadRequest('企业微信消息 XML 解析失败: %s' % e) from e
    if message is None:
        raise IMBadRequest('企业微信消息 XML 解析失败')
    return message


def reply_message(chat_name, message):
    """根据企业微信消息生成回复规格（事件消息回欢迎语，其余走 Chat 场景链）。"""
    if im_chat.is_event_message(message):
        return {'type': 'text', 'content': '欢迎使用智能助手'}
    text = im_chat.message_input_text(message)
    sender = getattr(message, 'source', '') or 'unknown'
    session_id = 'wework-%s' % sender
    result = im_chat.ask_chat(chat_name, text, username='wework:%s' % sender, session_id=session_id)
    if result['status'] != 0:
        im_chat.log_chat_failure('wework', chat_name, result)
    return im_chat.build_reply_spec(result)


class WeworkBot(BaseMyappView):
    route_base = '/wework'

    @expose('/chatgpt/<string:chat_name>', methods=['GET', 'POST'])
    def chatgpt(self, chat_name):
        try:
            cfg = get_wework_conf()
            crypto = build_wework_crypto(cfg['token'], cfg['encoding_aes_key'], cfg['corp_id'])
            msg_signature = request.args.get('msg_signature', '')
            timestamp = request.args.get('timestamp', '')
            nonce = request.args.get('nonce', '')
            if request.method == 'GET':
                echostr = request.args.get('echostr', '')
                plain = verify_wework_url(crypto, msg_signature, timestamp, nonce, echostr)
                return Response(plain, status=200, mimetype='text/plain')
            encrypted_xml = request.get_data(as_text=True)
            plain_xml = decrypt_wework_message(crypto, encrypted_xml, msg_signature, timestamp, nonce)
            message = parse_enterprise_xml(plain_xml)
            spec = reply_message(chat_name, message)
            reply = im_chat.build_enterprise_reply(message, spec)
            reply_nonce = random_string(16)
            reply_timestamp = str(int(time.time()))
            encrypted_reply = encrypt_wework_message(crypto, reply, reply_nonce, reply_timestamp)
            return Response(encrypted_reply, status=200, mimetype='application/xml')
        except IMConfigError as e:
            LOG.error('企业微信机器人配置缺失: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 503
        except IMSignatureError as e:
            return Response(str(e), status=401, mimetype='text/plain')
        except IMBadRequest as e:
            return jsonify({'status': 1, 'message': str(e)}), 400
        except IMChatError as e:
            LOG.error('企业微信机器人对话失败: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 502
        except IMError as e:
            LOG.error('企业微信机器人处理失败: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 500


appbuilder.add_view_no_menu(WeworkBot)
