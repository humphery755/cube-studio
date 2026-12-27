"""消息推送渠道真实化（04-管理.md G3-1）。

推送是通知族的公共底座：G3-2 报警记录、G3-3 审批流（push_resource_apply）等全部消费。
本模块封装：
- 三家预设发送器按各自官方协议 POST markdown 消息（企业微信/钉钉/飞书），加通用 webhook。
- 渠道匹配（PUSH_CHANNELS：渠道名→{type, webhook_url, receivers, secret, body_template}）。
- 失败语义（SG-2 对抗复核）：网络异常/超时/非 2xx/平台错误码 按系统错误处置——
  写 Message 表失败态+ERROR 日志+上抛，禁止 WARN 后视为成功（审批单丢单=审批人无感知）。
  未命中任何渠道=业务降级：显式 WARN，不视为成功也不报错。
"""
import base64
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import quote_plus

import requests

from myapp.exceptions import MyappException
from myapp import conf

logger = logging.getLogger(__name__)

# 企微/钉钉 markdown 内容协议上限 4096 字节，保留余量防超限被拒
_MAX_CONTENT_BYTES = 3800
_TIMEOUT_SECOND = 10


class PushSendError(MyappException):
    """渠道下发出错（网络/超时/非2xx/平台错误码）。继承 MyappException，统一错误面。"""
    pass


def _clip(content):
    """按字节裁剪到协议上限，避免中文按字符截断出乱码。"""
    text = str(content or '')
    if len(text.encode('utf-8', errors='ignore')) <= _MAX_CONTENT_BYTES:
        return text
    clipped = text.encode('utf-8', errors='ignore')[:_MAX_CONTENT_BYTES]
    return clipped.decode('utf-8', errors='ignore').rstrip('\n') + '\n...(内容过长已截断)'


def _post_json(url, payload, headers=None):
    """POST JSON，非 2xx 即失败。网络异常/超时由 requests 抛，交由调用方按系统错误处置。"""
    try:
        resp = requests.post(url, json=payload, timeout=_TIMEOUT_SECOND, headers=headers)
    except requests.exceptions.RequestException as e:
        raise PushSendError('webhook POST 失败: %s' % e)
    if not (200 <= resp.status_code < 300):
        body = resp.text[:500] if hasattr(resp, 'text') else ''
        raise PushSendError('webhook 返回非 2xx: HTTP %s %s' % (resp.status_code, body))
    try:
        return resp.json()
    except Exception:
        return {}


def send_wechat(url, content):
    """企业微信群机器人 markdown 协议：{"msgtype":"markdown","markdown":{"content":...}}"""
    payload = {"msgtype": "markdown", "markdown": {"content": _clip(content)}}
    data = _post_json(url, payload)
    if data.get('errcode', 0) != 0:
        raise PushSendError('企业微信返回错误: %s %s' % (data.get('errcode'), data.get('errmsg')))
    return data


def _dingtalk_sign(url, secret):
    """钉钉机器人加签：timestamp + '\\n' + secret 的 HMAC-SHA256 再 base64 + urlencode。"""
    timestamp = int(round(time.time() * 1000))
    string_to_sign = '%s\n%s' % (timestamp, secret)
    hmac_code = hmac.new(
        secret.encode('utf-8'), string_to_sign.encode('utf-8'), digestmod=hashlib.sha256).digest()
    sign = quote_plus(base64.b64encode(hmac_code))
    sep = '&' if '?' in url else '?'
    return '%s%stimestamp=%s&sign=%s' % (url, sep, timestamp, sign)


def send_dingtalk(url, title, content, secret=None):
    """钉钉群机器人 markdown 协议：{"msgtype":"markdown","markdown":{"title","text":{"content"}}}。
    secret 配置后按加签协议拼接 timestamp/sign 后再发。"""
    if secret:
        url = _dingtalk_sign(url, str(secret))
    payload = {"msgtype": "markdown",
               "markdown": {"title": _clip(title)[:100], "text": {"content": _clip(content)}}}
    data = _post_json(url, payload)
    if data.get('errcode', 0) != 0:
        raise PushSendError('钉钉返回错误: %s %s' % (data.get('errcode'), data.get('errmsg')))
    return data


def send_feishu(url, title, content):
    """飞书群机器人 interactive 卡片协议：{"msg_type":"interactive","card":{"header","elements"}}。"""
    payload = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {"template": "blue", "title": {"tag": "plain_text", "content": _clip(title)[:100]}},
            "elements": [{"tag": "markdown", "content": _clip(content)}],
        },
    }
    data = _post_json(url, payload)
    # 新协议返回 code，旧协议返回 StatusCode 字段
    code = data.get('code', data.get('StatusCode', -1))
    if code != 0:
        raise PushSendError('飞书返回错误: %s %s' % (code, data.get('msg', data.get('StatusMessage', ''))))
    return data


def send_webhook(url, content, title='', body_template=None, headers=None):
    """通用 webhook：body_template 用 $title/$content 占位渲染（string.Template，避免 JSON 花括号冲突）；
    未配置模板则默认 JSON {"title":.., "content":..}。非 2xx 即失败。"""
    if body_template:
        from string import Template
        try:
            body = Template(str(body_template)).substitute(title=title, content=content)
        except (KeyError, ValueError) as e:
            raise PushSendError('webhook body_template 渲染失败(仅支持 $title/$content 占位): %s' % e)
        try:
            payload = json.loads(body)
        except ValueError as e:
            raise PushSendError('webhook body_template 渲染结果非法 JSON: %s' % e)
    else:
        payload = {"title": title, "content": content}
    return _post_json(url, payload, headers=headers)


def _send_channel(channel, title, content):
    """按渠道 type 分发到对应发送器与协议。"""
    ch_type = str(channel.get('type', 'webhook')).lower()
    url = channel.get('webhook_url', '')
    if not url:
        raise PushSendError('渠道未配置 webhook_url')
    if ch_type == 'wechat':
        return send_wechat(url, content)
    if ch_type == 'dingtalk':
        return send_dingtalk(url, title, content, secret=channel.get('secret'))
    if ch_type == 'feishu':
        return send_feishu(url, title, content)
    # 通用 webhook
    return send_webhook(url, content, title,
                        body_template=channel.get('body_template'), headers=channel.get('headers'))


def _match_channels(receivers):
    """接收人→渠道映射：渠道 receiver 列表为空=广播（命中所有推送）；
    非空则按与推送接收人是否有交集命中。"""
    from myapp import conf
    matched = []
    receivers = set(receivers or [])
    for name, ch in (conf.get('PUSH_CHANNELS', {}) or {}).items():
        ch_receivers = set(ch.get('receivers') or [])
        if not ch_receivers or (receivers & ch_receivers):
            matched.append((name, ch))
    return matched


def push(receivers, title, content, source='platform', level='info', link=None):
    """推送入口：渠道匹配→逐渠道发送→落 Message 表；发送失败写失败态+ERROR+上抛。

    receivers: 接收人用户名列表（可含 'all' 平台广播）。
    source: 消息来源（渠道名或触发域，供 Message 表溯源）。
    返回命中的渠道名列表；未命中任何渠道=业务降级，显式 WARN 后返回 []。
    """
    receivers = [str(r) for r in (receivers or []) if r]
    if not receivers:
        logger.warning('推送接收人为空，放弃（标题=%s）', title)
        return []
    matched = _match_channels(receivers)
    if not matched:
        logger.warning('未配置命中渠道（PUSH_CHANNELS），接收人=%s 标题=%s，消息 %s 未投递',
                       receivers, title, content[:50])
        return []

    sent = []
    for name, ch in matched:
        try:
            _send_channel(ch, title, content)
        except Exception as e:
            err = '渠道[%s]推送失败: %s' % (name, e)
            logger.error(err)  # 系统错误 → ERROR，非 WARN
            record_message(receivers, title, content, source=source, level=level,
                           link=link, status='failed', err_msg=str(e)[:1000])
            raise MyappException(err) from e
        record_message(receivers, title, content, source=source, level=level,
                       link=link, status='success')
        sent.append(name)
    return sent


def record_message(receivers, title, content, source='platform', level='info', link=None,
                   status='success', err_msg=None):
    """写 Message 表（每接收人一行，各自独立已读）。供推送与 pushgateway 转发共用。"""
    from myapp import db
    from myapp.models.model_message import Message
    receivers = [str(r) for r in (receivers or []) if r] or ['all']
    rows = []
    for receiver in receivers:
        row = Message(
            level=level, title=title, message=content, source=source,
            receiver=receiver, unread=True, status=status,
            err_msg=err_msg, link=link,
        )
        db.session.add(row)
        rows.append(row)
    db.session.commit()
    return rows


def push_alert(title, content, level='warning', source='pushgateway', receiver='all'):
    """平台级报警（G3-2 pushgateway/alertmanager 转发同写此表）：先落 Message 表留痕
    （渠道未配置也记录），再经广播渠道转发；转发失败写失败态+ERROR+上抛（同 push 失败语义）。"""
    record_message([receiver], title, content, source=source, level=level, status='success')
    for name, ch in _match_channels([receiver]):
        try:
            _send_channel(ch, title, content)
        except Exception as e:
            err = '渠道[%s]报警转发失败: %s' % (name, e)
            logger.error(err)
            record_message([receiver], title, content, source=source, level=level,
                           status='failed', err_msg=str(e)[:1000])
            raise MyappException(err) from e
    return True