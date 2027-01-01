"""IM 机器人对话桥接与被动回复构造（WP-J3：DOC-34）。

职责分离：
  - 对话能力不重造：所有 IM 消息统一走平台既有 Chat 场景调用链
    （view_chat.Chat_View_Base.chat，支持 openai/aihub/图文音/知识库/开关）；
  - 协议转换：把微信/企业微信消息转为用户输入文本，把 Chat 结果项组装为
    平台支持的被动回复类型（text / image / voice / video，复用 wechatpy）。
"""
import logging

from myapp.utils.im_crypto import IMBadRequest, IMError

LOG = logging.getLogger(__name__)

SUPPORTED_REPLY_TYPES = ('text', 'image', 'voice', 'video')


class IMChatError(IMError):
    """IM 对话调用失败（Chat 场景不存在/返回失败状态等）。"""


def is_event_message(message):
    """判断是否为微信事件消息（subscribe 等，不进入对话）。"""
    return getattr(message, 'type', '') == 'event'


def message_input_text(message):
    """把微信消息转为对话输入文本（支持 text/image/voice/video 四类消息）。"""
    msg_type = getattr(message, 'type', '')
    if msg_type == 'text':
        content = (getattr(message, 'content', '') or '').strip()
        if not content:
            raise IMBadRequest('文本消息内容为空')
        return content
    if msg_type == 'image':
        return '[图片消息]'
    if msg_type == 'voice':
        return '[语音消息]'
    if msg_type == 'video':
        return '[视频消息]'
    raise IMBadRequest('暂不支持的微信消息类型: %s' % msg_type)


def ask_chat(chat_name, search_text, username, session_id=None, enable_history=True):
    """调用平台 Chat 场景链完成一次同步对话。

    返回 {'status': int, 'message': str, 'text': str, 'items': list}。
    Chat 场景不存在 / 上游模型报错时 status=1（由调用方显式回复给用户并记 ERROR）。
    """
    from myapp.views.view_chat import Chat_View_Base

    args = {
        'search_text': search_text,
        'username': username,
        'session_id': session_id or ('im-' + username),
        'history': enable_history,
        'stream': False,
    }
    view = Chat_View_Base()
    result = view.chat(chat_name, args=args)
    if hasattr(result, 'get_json'):
        data = result.get_json()
        if data is None:
            raise IMChatError('Chat 接口返回非 JSON 响应（HTTP %s）' % getattr(result, 'status_code', '?'))
    else:
        data = result
    if not isinstance(data, dict):
        raise IMChatError('Chat 接口返回格式异常: %r' % (data,))
    items = data.get('result') or []
    if not isinstance(items, list):
        items = []
    text = '\n'.join(str(item.get('text', '')) for item in items if isinstance(item, dict) and item.get('text'))
    if not text:
        text = str(data.get('message', '') or '')
    return {
        'status': data.get('status', 1),
        'message': str(data.get('message', '') or ''),
        'text': text,
        'items': items,
    }


def build_reply_spec(result):
    """把 ask_chat 结果转为被动回复规格（text/image/voice/video）。"""
    items = result.get('items') or []
    for item in items:
        if not isinstance(item, dict):
            continue
        reply_type = item.get('type') or item.get('media_type')
        if reply_type in ('image', 'voice', 'video') and item.get('media_id'):
            spec = {'type': reply_type, 'media_id': str(item['media_id'])}
            if reply_type == 'video':
                spec['title'] = str(item.get('title', '') or '')
                spec['description'] = str(item.get('description', '') or '')
            return spec
    text = result.get('text') or result.get('message') or ''
    return {'type': 'text', 'content': str(text)}


def build_wechat_reply(message, spec):
    """构造微信公众号被动回复对象（wechatpy.replies）。"""
    from wechatpy import create_reply
    from wechatpy.replies import ImageReply, TextReply, VideoReply, VoiceReply

    reply_type = spec.get('type', 'text')
    if reply_type not in SUPPORTED_REPLY_TYPES:
        raise IMBadRequest('不支持的公众号回复类型: %s' % reply_type)
    if reply_type == 'text':
        reply = TextReply(message=message, content=spec.get('content', ''))
    elif reply_type == 'image':
        _require_media_id(spec, 'image')
        reply = ImageReply(message=message, media_id=spec['media_id'])
    elif reply_type == 'voice':
        _require_media_id(spec, 'voice')
        reply = VoiceReply(message=message, media_id=spec['media_id'])
    else:
        _require_media_id(spec, 'video')
        reply = VideoReply(message=message, media_id=spec['media_id'])
        reply.title = spec.get('title', '')
        reply.description = spec.get('description', '')
    return create_reply(reply, message)


def build_enterprise_reply(message, spec):
    """构造企业微信被动回复对象（wechatpy.enterprise.replies，文本内容支持 markdown）。"""
    from wechatpy.enterprise import create_reply
    from wechatpy.enterprise.replies import ImageReply, TextReply, VideoReply, VoiceReply

    reply_type = spec.get('type', 'text')
    if reply_type not in SUPPORTED_REPLY_TYPES:
        raise IMBadRequest('不支持的企业微信回复类型: %s' % reply_type)
    if reply_type == 'text':
        reply = TextReply(message=message, content=spec.get('content', ''))
    elif reply_type == 'image':
        _require_media_id(spec, 'image')
        reply = ImageReply(message=message, media_id=spec['media_id'])
    elif reply_type == 'voice':
        _require_media_id(spec, 'voice')
        reply = VoiceReply(message=message, media_id=spec['media_id'])
    else:
        _require_media_id(spec, 'video')
        reply = VideoReply(message=message, media_id=spec['media_id'])
        reply.title = spec.get('title', '')
        reply.description = spec.get('description', '')
    return create_reply(reply, message)


def _require_media_id(spec, reply_type):
    if not spec.get('media_id'):
        raise IMBadRequest('%s 回复缺少 media_id' % reply_type)


def log_chat_failure(platform, chat_name, result):
    """Chat 返回失败状态时记录 ERROR 日志（不吞异常，调用方据结果显式答复）。"""
    LOG.error('[%s] 对话场景 %s 调用失败: status=%s message=%s',
              platform, chat_name, result.get('status'), result.get('message'))
