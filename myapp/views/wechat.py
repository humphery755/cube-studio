import datetime
import json
import os
import time

import pysnooper
from flask import jsonify, request, send_file
from flask_appbuilder import expose
from wechatpy import WeChatClient
from wechatpy.exceptions import InvalidSignatureException
from wechatpy.utils import check_signature

from myapp import appbuilder
from myapp.views.base import BaseMyappView

JSAPI_TICKET = ''
JSAPI_TICKET_TIME = datetime.datetime.now()

APPID = os.getenv('WECHAT_APPID', '')
APPSECRET = os.getenv('WECHAT_APPSECRET', '')

_wechat_client = None


def _get_wechat_client():
    """按需创建 wechatpy 客户端（内部按 expires_at 缓存/刷新 access_token）。"""
    global _wechat_client
    if _wechat_client is None:
        if not APPID or not APPSECRET:
            raise RuntimeError('微信公众号凭证未配置：请设置环境变量 WECHAT_APPID / WECHAT_APPSECRET')
        _wechat_client = WeChatClient(APPID, APPSECRET)
    return _wechat_client


class Wechat(BaseMyappView):
    route_base = '/wechat'
    default_view = 'token'   # 设置进入蓝图的默认访问视图（没有设置网址的情况下）

    @expose('/xx.txt')
    @pysnooper.snoop()
    def verify(self):
        with open('xx.txt', mode='w') as file:
            file.write('xxx')
        return send_file(os.path.join(os.getcwd(), 'xx.txt'))

    @expose('/token')
    @pysnooper.snoop()
    def token(self):
        data = request.json or {}
        data.update(request.args)
        signature = data.get('signature', '')
        timestamp = data.get('timestamp', '')
        nonce = data.get('nonce', '')
        echostr = data.get('echostr', '')
        token = "cubestudio"  # 请按照公众平台官网\基本配置中信息填写
        try:
            check_signature(token, signature, timestamp, nonce)
            return echostr
        except InvalidSignatureException:
            return ""

    @pysnooper.snoop()
    def refresh_access_token(self):
        return _get_wechat_client().access_token

    @expose('/jsapi', methods=['GET', 'POST'])
    @pysnooper.snoop()
    def jsapi(self):
        _args = request.json or {}
        _args.update(json.loads(request.args.get('form_data', "{}")))
        _args.update(request.args)
        url = _args.get('url', '')
        nonceStr = 'cubestudio'
        timestamp = str(int(time.time()))

        global JSAPI_TICKET, JSAPI_TICKET_TIME
        client = _get_wechat_client()
        if not JSAPI_TICKET or (datetime.datetime.now() - JSAPI_TICKET_TIME).total_seconds() > 7000:
            ticket = client.jsapi.get_ticket().get('ticket', '')
            if ticket:
                JSAPI_TICKET = ticket
                JSAPI_TICKET_TIME = datetime.datetime.now()

        hashcode = client.jsapi.get_jsapi_signature(nonceStr, JSAPI_TICKET, timestamp, url)

        return jsonify({
            "code": 0,
            "message": "success",
            "data": {
                "nonceStr": nonceStr,
                "timestamp": timestamp,
                "signature": hashcode,
                "appId": APPID,
                "jsapi_ticket": JSAPI_TICKET
            }
        })


# add_view_no_menu添加视图，但是没有菜单栏显示
appbuilder.add_view_no_menu(Wechat)
