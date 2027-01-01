"""微信公众号对话入口（WP-J3：DOC-34，官方文档 特殊接口详情/06-智能体与对话 §微信公众号）。

路由（与既有 myapp/views/wechat.py 的 /wechat/token、/wechat/jsapi 并存，不重复注册）：
  - GET/POST /wechat/chatgpt/<chat_name>：
      GET 使用 signature/timestamp/nonce 做 SHA1 验签并回显 echostr（回调 URL 验证）；
      POST 解密微信加密 XML（wechatpy.crypto.WeChatCrypto）→ 平台 Chat 场景链 →
            加密 XML 被动回复（支持 text/image/voice/video）。
  - GET /wechat/MP_verify_<token>.txt：公众号域名校验文件（内容为文件名中的 token）。

配置：WECHAT_TOKEN / WECHAT_ENCODING_AES_KEY / WECHAT_APPID（conf.get / 环境变量），缺失显式报错。
"""
import logging
import time

from flask import Response, jsonify, request
from flask_appbuilder import expose
from wechatpy import parse_message
from wechatpy.utils import random_string

from myapp import appbuilder
from myapp.utils import im_chat
from myapp.utils.im_chat import IMChatError
from myapp.utils.im_crypto import (
    IMBadRequest, IMConfigError, IMError, IMSignatureError,
    build_wechat_crypto, decrypt_wechat_message, encrypt_wechat_message,
    get_wechat_conf, verify_wechat_signature,
)
from myapp.views.base import BaseMyappView

LOG = logging.getLogger(__name__)


def parse_official_xml(xml_text):
    """解析公众号明文 XML 为 wechatpy 消息对象。"""
    if not xml_text or not str(xml_text).strip():
        raise IMBadRequest('微信公众号回调报文为空')
    try:
        message = parse_message(xml_text)
    except Exception as e:
        raise IMBadRequest('微信公众号消息 XML 解析失败: %s' % e) from e
    if message is None:
        raise IMBadRequest('微信公众号消息 XML 解析失败')
    return message


def reply_message(chat_name, message):
    """根据公众号消息生成回复规格（事件回欢迎语，文本/图片/语音/视频走 Chat 场景链）。"""
    if im_chat.is_event_message(message):
        return {'type': 'text', 'content': '欢迎使用智能助手'}
    text = im_chat.message_input_text(message)
    sender = getattr(message, 'source', '') or 'unknown'
    session_id = 'wechat-%s' % sender
    result = im_chat.ask_chat(chat_name, text, username='wechat:%s' % sender, session_id=session_id)
    if result['status'] != 0:
        im_chat.log_chat_failure('wechat', chat_name, result)
    return im_chat.build_reply_spec(result)


class WechatBot(BaseMyappView):
    route_base = '/wechat'

    @expose('/chatgpt/<string:chat_name>', methods=['GET', 'POST'])
    def chatgpt(self, chat_name):
        try:
            if request.method == 'GET':
                cfg = get_wechat_conf(require=('token',))
                signature = request.args.get('signature', '')
                timestamp = request.args.get('timestamp', '')
                nonce = request.args.get('nonce', '')
                echostr = request.args.get('echostr', '')
                if not verify_wechat_signature(cfg['token'], signature, timestamp, nonce):
                    return Response('invalid signature', status=401, mimetype='text/plain')
                if not echostr:
                    raise IMBadRequest('微信公众号 URL 验证缺少 echostr')
                return Response(echostr, status=200, mimetype='text/plain')

            cfg = get_wechat_conf(require=('token', 'encoding_aes_key', 'app_id'))
            crypto = build_wechat_crypto(cfg['token'], cfg['encoding_aes_key'], cfg['app_id'])
            msg_signature = request.args.get('msg_signature', '')
            timestamp = request.args.get('timestamp', '')
            nonce = request.args.get('nonce', '')
            encrypted_xml = request.get_data(as_text=True)
            plain_xml = decrypt_wechat_message(crypto, encrypted_xml, msg_signature, timestamp, nonce)
            message = parse_official_xml(plain_xml)
            spec = reply_message(chat_name, message)
            reply = im_chat.build_wechat_reply(message, spec)
            reply_nonce = random_string(16)
            reply_timestamp = str(int(time.time()))
            encrypted_reply = encrypt_wechat_message(crypto, reply, reply_nonce, reply_timestamp)
            return Response(encrypted_reply, status=200, mimetype='application/xml')
        except IMConfigError as e:
            LOG.error('微信公众号机器人配置缺失: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 503
        except IMSignatureError as e:
            return Response(str(e), status=401, mimetype='text/plain')
        except IMBadRequest as e:
            return jsonify({'status': 1, 'message': str(e)}), 400
        except IMChatError as e:
            LOG.error('微信公众号机器人对话失败: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 502
        except IMError as e:
            LOG.error('微信公众号机器人处理失败: %s', e)
            return jsonify({'status': 1, 'message': str(e)}), 500

    @expose('/MP_verify_<string:token>.txt', methods=['GET'])
    def mp_verify(self, token):
        """公众号域名校验文件：内容为文件名中的校验串。"""
        return Response(token, status=200, mimetype='text/plain')


appbuilder.add_view_no_menu(WechatBot)
