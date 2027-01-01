"""WP-J3 IM 机器人测试：钉钉/微信公众号/企业微信 回调验签、XML 解析与被动回复、配置缺失显式报错。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_chat_im_bots.py'
"""
import base64
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from wechatpy import parse_message as parse_official
from wechatpy.enterprise import parse_message as parse_enterprise

from myapp import app, conf
from myapp.utils import im_chat
from myapp.utils.im_crypto import (
    IMBadRequest, IMConfigError, IMServiceError,
    build_wechat_crypto, build_wework_crypto, dingtalk_signature, wechat_signature,
)
from myapp.views import view_chat_dingtalk, view_chat_wechat, view_chat_wework

CONF_KEYS = (
    'WECHAT_TOKEN', 'WECHAT_ENCODING_AES_KEY', 'WECHAT_APPID',
    'WEWORK_TOKEN', 'WEWORK_ENCODING_AES_KEY', 'WEWORK_CORPID',
    'DINGTALK_APP_SECRET',
)
_MISSING = object()


def _aes_key():
    return base64.b64encode(os.urandom(32)).decode('utf-8').rstrip('=')


def _conf_patch(test_case, mapping):
    """临时设置/清空 IM 配置项（conf + 环境变量），用例结束自动还原。"""
    for key in CONF_KEYS:
        old_conf = conf.get(key, _MISSING)
        old_env = os.environ.get(key, _MISSING)
        if key in mapping:
            value = mapping[key]
            if value is None:
                conf.pop(key, None)
                os.environ.pop(key, None)
            else:
                conf[key] = value
                os.environ[key] = value

        def restore(k=key, oc=old_conf, oe=old_env):
            if oc is _MISSING:
                conf.pop(k, None)
            else:
                conf[k] = oc
            if oe is _MISSING:
                os.environ.pop(k, None)
            else:
                os.environ[k] = oe

        test_case.addCleanup(restore)


def _envelope_field(xml_text, tag):
    root = ET.fromstring(xml_text)
    node = root.find(tag)
    if node is None or node.text is None:
        raise AssertionError('信封缺少字段 %s' % tag)
    return node.text


def _official_xml(msg_type, extra=''):
    body = {
        'text': '<Content><![CDATA[你好]]></Content>',
        'image': '<MediaId><![CDATA[img-media-1]]></MediaId><PicUrl><![CDATA[http://x/a.jpg]]></PicUrl>',
        'voice': '<MediaId><![CDATA[voice-media-1]]></MediaId><Format><![CDATA[amr]]></Format>',
        'video': '<MediaId><![CDATA[video-media-1]]></MediaId><ThumbMediaId><![CDATA[thumb-1]]></ThumbMediaId>',
    }[msg_type]
    return ('<xml><ToUserName><![CDATA[gh_account]]></ToUserName>'
            '<FromUserName><![CDATA[openid-1]]></FromUserName>'
            '<CreateTime>1700000000</CreateTime>'
            '<MsgType><![CDATA[%s]]></MsgType>%s%s</xml>' % (msg_type, body, extra))


def _enterprise_xml(msg_type):
    body = {
        'text': '<Content><![CDATA[企业你好]]></Content>',
        'image': '<PicUrl><![CDATA[http://x/a.jpg]]></PicUrl><MediaId><![CDATA[img-media-1]]></MediaId>',
        'voice': '<MediaId><![CDATA[voice-media-1]]></MediaId><Format><![CDATA[amr]]></Format>',
        'video': '<MediaId><![CDATA[video-media-1]]></MediaId><ThumbMediaId><![CDATA[thumb-1]]></ThumbMediaId>',
    }[msg_type]
    return ('<xml><ToUserName><![CDATA[ww-corp]]></ToUserName>'
            '<FromUserName><![CDATA[user-1]]></FromUserName>'
            '<CreateTime>1700000000</CreateTime>'
            '<MsgType><![CDATA[%s]]></MsgType>%s'
            '<MsgId>1</MsgId><AgentID>1000002</AgentID></xml>' % (msg_type, body))


def _chat_result(text='回答内容', items=None):
    return {'status': 0, 'message': 'success', 'text': text,
            'items': items if items is not None else [{'text': text}]}


class ImRouteTest(unittest.TestCase):
    def test_routes_registered_without_wechat_conflict(self):
        rules = {r.rule: r.endpoint for r in app.url_map.iter_rules()}
        self.assertEqual(rules['/dingtalk/chatgpt/<string:chat_name>'], 'DingTalkBot.chatgpt')
        self.assertEqual(rules['/wework/chatgpt/<string:chat_name>'], 'WeworkBot.chatgpt')
        self.assertEqual(rules['/wechat/chatgpt/<string:chat_name>'], 'WechatBot.chatgpt')
        self.assertEqual(rules['/wechat/MP_verify_<string:token>.txt'], 'WechatBot.mp_verify')
        # 既有 wechat.py 的 /wechat/token、/wechat/jsapi 仍由 Wechat 视图负责，未被覆盖
        self.assertEqual(rules['/wechat/token'], 'Wechat.token')
        self.assertEqual(rules['/wechat/jsapi'], 'Wechat.jsapi')


class DingTalkTest(unittest.TestCase):
    SECRET = 'dt-secret'

    def _signed_headers(self, timestamp='1700000000000', secret=SECRET):
        return {'timestamp': timestamp, 'sign': dingtalk_signature(timestamp, secret)}

    def test_signature_roundtrip_and_reject(self):
        _conf_patch(self, {'DINGTALK_APP_SECRET': self.SECRET})
        client = app.test_client()
        payload = {'msgtype': 'text', 'text': {'content': '你好'},
                   'senderStaffId': 'staff-1', 'conversationId': 'conv-1',
                   'sessionWebhook': 'https://oapi.dingtalk.com/robot/sendBySession?session=x'}
        with mock.patch.object(view_chat_dingtalk, 'dispatch') as dispatch:
            resp = client.post('/dingtalk/chatgpt/demo', json=payload,
                               headers=self._signed_headers())
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()['status'], 0)
            dispatch.assert_called_once_with('demo', payload)
            dispatch.reset_mock()
            resp = client.post('/dingtalk/chatgpt/demo', json=payload,
                               headers={'timestamp': '1700000000000', 'sign': 'bad-sign'})
            self.assertEqual(resp.status_code, 401)
            dispatch.assert_not_called()

    def test_missing_config_returns_explicit_503(self):
        _conf_patch(self, {'DINGTALK_APP_SECRET': None})
        client = app.test_client()
        resp = client.post('/dingtalk/chatgpt/demo', json={'msgtype': 'text', 'text': {'content': 'x'}},
                           headers=self._signed_headers())
        self.assertEqual(resp.status_code, 503)
        body = resp.get_json()
        self.assertEqual(body['status'], 1)
        self.assertIn('DINGTALK_APP_SECRET', body['message'])

    def test_non_text_message_rejected_with_400(self):
        _conf_patch(self, {'DINGTALK_APP_SECRET': self.SECRET})
        client = app.test_client()
        resp = client.post('/dingtalk/chatgpt/demo', json={'msgtype': 'picture', 'content': {}},
                           headers=self._signed_headers())
        self.assertEqual(resp.status_code, 400)
        self.assertIn('暂不支持', resp.get_json()['message'])

    def test_process_message_calls_chat_and_posts_markdown(self):
        payload = {'msgtype': 'text', 'text': {'content': '你好'},
                   'senderStaffId': 'staff-1', 'conversationId': 'conv-1',
                   'sessionWebhook': 'https://oapi.dingtalk.com/robot/sendBySession?session=x'}
        fake_resp = mock.Mock(status_code=200)
        fake_resp.json.return_value = {'errcode': 0, 'errmsg': 'ok'}
        with mock.patch.object(im_chat, 'ask_chat', return_value=_chat_result('钉钉回答')) as ask, \
                mock.patch.object(view_chat_dingtalk.requests, 'post', return_value=fake_resp) as post:
            content = view_chat_dingtalk.process_dingtalk_message('demo', payload)
        self.assertEqual(content, '钉钉回答')
        ask.assert_called_once()
        self.assertEqual(ask.call_args[0][0], 'demo')
        self.assertEqual(ask.call_args[0][1], '你好')
        self.assertEqual(ask.call_args[1]['username'], 'dingtalk:staff-1')
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args[0], payload['sessionWebhook'])
        self.assertEqual(kwargs['json']['msgtype'], 'markdown')
        self.assertEqual(kwargs['json']['markdown']['text'], '钉钉回答')

    def test_send_reply_errcode_and_missing_webhook_raise(self):
        with self.assertRaises(IMServiceError):
            view_chat_dingtalk.send_dingtalk_reply('', 'x')
        fake_resp = mock.Mock(status_code=200)
        fake_resp.json.return_value = {'errcode': 310000, 'errmsg': 'sign not match'}
        with mock.patch.object(view_chat_dingtalk.requests, 'post', return_value=fake_resp):
            with self.assertRaises(IMServiceError) as ctx:
                view_chat_dingtalk.send_dingtalk_reply('http://hook', 'x')
        self.assertIn('310000', str(ctx.exception))


class WechatOfficialTest(unittest.TestCase):
    TOKEN = 'wx-token'
    APPID = 'wx-appid'

    def _setup_conf(self):
        self.aes_key = _aes_key()
        _conf_patch(self, {
            'WECHAT_TOKEN': self.TOKEN,
            'WECHAT_ENCODING_AES_KEY': self.aes_key,
            'WECHAT_APPID': self.APPID,
        })

    def test_url_verification_echostr(self):
        _conf_patch(self, {'WECHAT_TOKEN': self.TOKEN})
        client = app.test_client()
        timestamp, nonce, echostr = '1700000000', 'nonce1', 'echo-123'
        signature = wechat_signature(self.TOKEN, timestamp, nonce)
        resp = client.get('/wechat/chatgpt/demo', query_string={
            'signature': signature, 'timestamp': timestamp, 'nonce': nonce, 'echostr': echostr})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data.decode('utf-8'), echostr)
        resp = client.get('/wechat/chatgpt/demo', query_string={
            'signature': 'wrong', 'timestamp': timestamp, 'nonce': nonce, 'echostr': echostr})
        self.assertEqual(resp.status_code, 401)

    def test_mp_verify_file_returns_token(self):
        client = app.test_client()
        resp = client.get('/wechat/MP_verify_abc123XYZ.txt')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data.decode('utf-8'), 'abc123XYZ')

    def test_missing_token_returns_explicit_503(self):
        _conf_patch(self, {'WECHAT_TOKEN': None})
        client = app.test_client()
        resp = client.get('/wechat/chatgpt/demo', query_string={
            'signature': 'x', 'timestamp': '1', 'nonce': '2', 'echostr': 'e'})
        self.assertEqual(resp.status_code, 503)
        self.assertIn('WECHAT_TOKEN', resp.get_json()['message'])

    def test_encrypted_text_message_roundtrip(self):
        self._setup_conf()
        crypto = build_wechat_crypto(self.TOKEN, self.aes_key, self.APPID)
        nonce, timestamp = 'nonce-enc', '1700000000'
        envelope = crypto.encrypt_message(_official_xml('text'), nonce, timestamp)
        msg_sig = _envelope_field(envelope, 'MsgSignature')
        ts = _envelope_field(envelope, 'TimeStamp')
        nc = _envelope_field(envelope, 'Nonce')
        with mock.patch.object(im_chat, 'ask_chat', return_value=_chat_result('公众号回答')) as ask:
            resp = app.test_client().post(
                '/wechat/chatgpt/demo',
                query_string={'msg_signature': msg_sig, 'timestamp': ts, 'nonce': nc},
                data=envelope, content_type='text/xml')
        self.assertEqual(resp.status_code, 200)
        ask.assert_called_once()
        self.assertEqual(ask.call_args[0][1], '你好')
        reply_xml = resp.data.decode('utf-8')
        plain = crypto.decrypt_message(
            reply_xml, _envelope_field(reply_xml, 'MsgSignature'),
            _envelope_field(reply_xml, 'TimeStamp'), _envelope_field(reply_xml, 'Nonce'))
        self.assertIn('<MsgType><![CDATA[text]]></MsgType>', plain)
        self.assertIn('公众号回答', plain)

    def test_bad_signature_returns_401(self):
        self._setup_conf()
        crypto = build_wechat_crypto(self.TOKEN, self.aes_key, self.APPID)
        envelope = crypto.encrypt_message(_official_xml('text'), 'n1', '1700000000')
        resp = app.test_client().post(
            '/wechat/chatgpt/demo',
            query_string={'msg_signature': 'bad', 'timestamp': '1700000000', 'nonce': 'n1'},
            data=envelope, content_type='text/xml')
        self.assertEqual(resp.status_code, 401)

    def test_supports_four_message_and_reply_types(self):
        for msg_type in ('text', 'image', 'voice', 'video'):
            message = parse_official(_official_xml(msg_type))
            self.assertEqual(message.type, msg_type)
            text = im_chat.message_input_text(message)
            self.assertTrue(text)
        self.assertIn('图片', im_chat.message_input_text(parse_official(_official_xml('image'))))
        message = parse_official(_official_xml('text'))
        reply = im_chat.build_wechat_reply(message, {'type': 'text', 'content': 'ok'})
        self.assertIn('<![CDATA[text]]>', reply.render())
        self.assertIn('ok', reply.render())
        specs = [
            ('image', {'type': 'image', 'media_id': 'img-m'}),
            ('voice', {'type': 'voice', 'media_id': 'voice-m'}),
            ('video', {'type': 'video', 'media_id': 'video-m', 'title': 't', 'description': 'd'}),
        ]
        for reply_type, spec in specs:
            xml = im_chat.build_wechat_reply(message, spec).render()
            self.assertIn('<![CDATA[%s]]>' % reply_type, xml)
            self.assertIn(spec['media_id'], xml)

    def test_unsupported_message_type_raises_bad_request(self):
        unknown = parse_official('<xml><ToUserName><![CDATA[gh]]></ToUserName>'
                                 '<FromUserName><![CDATA[u]]></FromUserName><CreateTime>1</CreateTime>'
                                 '<MsgType><![CDATA[location]]></MsgType></xml>')
        with self.assertRaises(IMBadRequest):
            im_chat.message_input_text(unknown)


class WeworkBotTest(unittest.TestCase):
    TOKEN = 'ww-token'
    CORP_ID = 'ww-corp'

    def _setup_conf(self):
        self.aes_key = _aes_key()
        _conf_patch(self, {
            'WEWORK_TOKEN': self.TOKEN,
            'WEWORK_ENCODING_AES_KEY': self.aes_key,
            'WEWORK_CORPID': self.CORP_ID,
        })

    def test_get_url_verification_returns_decrypted_echostr(self):
        self._setup_conf()
        crypto = build_wework_crypto(self.TOKEN, self.aes_key, self.CORP_ID)
        envelope = crypto.encrypt_message('echo-plain', 'n-verify', '1700000000')
        encrypt = _envelope_field(envelope, 'Encrypt')
        signature = _envelope_field(envelope, 'MsgSignature')
        ts = _envelope_field(envelope, 'TimeStamp')
        nonce = _envelope_field(envelope, 'Nonce')
        resp = app.test_client().get('/wework/chatgpt/demo', query_string={
            'msg_signature': signature, 'timestamp': ts, 'nonce': nonce, 'echostr': encrypt})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data.decode('utf-8'), 'echo-plain')

    def test_post_encrypted_message_returns_encrypted_markdown_reply(self):
        self._setup_conf()
        crypto = build_wework_crypto(self.TOKEN, self.aes_key, self.CORP_ID)
        envelope = crypto.encrypt_message(_enterprise_xml('text'), 'n-post', '1700000000')
        query = {
            'msg_signature': _envelope_field(envelope, 'MsgSignature'),
            'timestamp': _envelope_field(envelope, 'TimeStamp'),
            'nonce': _envelope_field(envelope, 'Nonce'),
        }
        with mock.patch.object(im_chat, 'ask_chat', return_value=_chat_result('**企业回复**')) as ask:
            resp = app.test_client().post('/wework/chatgpt/demo', query_string=query,
                                          data=envelope, content_type='text/xml')
        self.assertEqual(resp.status_code, 200)
        ask.assert_called_once()
        self.assertEqual(ask.call_args[0][1], '企业你好')
        reply_xml = resp.data.decode('utf-8')
        plain = crypto.decrypt_message(
            reply_xml, _envelope_field(reply_xml, 'MsgSignature'),
            _envelope_field(reply_xml, 'TimeStamp'), _envelope_field(reply_xml, 'Nonce'))
        self.assertIn('**企业回复**', plain)
        self.assertIn('<MsgType><![CDATA[text]]></MsgType>', plain)

    def test_bad_signature_returns_401(self):
        self._setup_conf()
        crypto = build_wework_crypto(self.TOKEN, self.aes_key, self.CORP_ID)
        envelope = crypto.encrypt_message(_enterprise_xml('text'), 'n1', '1700000000')
        resp = app.test_client().post(
            '/wework/chatgpt/demo',
            query_string={'msg_signature': 'bad', 'timestamp': '1700000000', 'nonce': 'n1'},
            data=envelope, content_type='text/xml')
        self.assertEqual(resp.status_code, 401)

    def test_missing_config_returns_explicit_503(self):
        _conf_patch(self, {'WEWORK_TOKEN': None, 'WEWORK_ENCODING_AES_KEY': None, 'WEWORK_CORPID': None})
        resp = app.test_client().get('/wework/chatgpt/demo', query_string={
            'msg_signature': 'x', 'timestamp': '1', 'nonce': '2', 'echostr': 'e'})
        self.assertEqual(resp.status_code, 503)
        self.assertIn('WEWORK_TOKEN', resp.get_json()['message'])

    def test_enterprise_four_message_and_reply_types(self):
        for msg_type in ('text', 'image', 'voice', 'video'):
            message = parse_enterprise(_enterprise_xml(msg_type))
            self.assertEqual(message.type, msg_type)
            self.assertTrue(im_chat.message_input_text(message))
        message = parse_enterprise(_enterprise_xml('text'))
        self.assertIn('**md**', im_chat.build_enterprise_reply(
            message, {'type': 'text', 'content': '**md**'}).render())
        for reply_type, spec in (
                ('image', {'type': 'image', 'media_id': 'img-m'}),
                ('voice', {'type': 'voice', 'media_id': 'voice-m'}),
                ('video', {'type': 'video', 'media_id': 'video-m', 'title': 't', 'description': 'd'})):
            xml = im_chat.build_enterprise_reply(message, spec).render()
            self.assertIn('<![CDATA[%s]]>' % reply_type, xml)
            self.assertIn(spec['media_id'], xml)


class ImCryptoConfigTest(unittest.TestCase):
    def test_invalid_aes_key_raises_config_error(self):
        with self.assertRaises(IMConfigError):
            build_wechat_crypto('t', 'short', 'app')
        with self.assertRaises(IMConfigError):
            build_wework_crypto('t', 'short', 'corp')

    def test_get_conf_requires_value(self):
        from myapp.utils.im_crypto import get_im_conf
        _conf_patch(self, {'WECHAT_APPID': None})
        with self.assertRaises(IMConfigError) as ctx:
            get_im_conf('WECHAT_APPID')
        self.assertIn('WECHAT_APPID', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
