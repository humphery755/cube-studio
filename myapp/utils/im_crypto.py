"""IM 机器人协议加解密与验签适配层（WP-J3：DOC-34 微信公众号/企业微信/钉钉智能聊天）。

选型：微信公众号、企业微信的签名/AES 加解密统一复用成熟开源库 wechatpy（MIT，
requirements 已固定 1.8.18）：
  - 公众号：wechatpy.crypto.WeChatCrypto（AES-CBC + PKCS7 + SHA1 签名）
  - 企业微信：wechatpy.enterprise.crypto.WeChatCrypto（WXBizMsgCrypt 等价实现）
钉钉回调验签为官方文档定义的标准 HMAC-SHA256（base64(HMAC-SHA256(timestamp + "\\n" + secret, secret))），
wechatpy 不覆盖钉钉协议，用标准库 hmac/hashlib 薄实现（无第三方依赖）。

所有 appid/secret/token/encoding_aes_key 统一从 config（conf.get）读取，兼容同名环境变量；
缺失时抛 IMConfigError 显式报错（铁律 11），不做静默默认值。
"""
import base64
import binascii
import hashlib
import hmac
import os

from myapp import conf


class IMError(Exception):
    """IM 机器人领域错误基类。"""


class IMConfigError(IMError):
    """IM 凭证/密钥配置缺失或不合法（显式报错，不降级）。"""


class IMSignatureError(IMError):
    """请求签名校验失败。"""


class IMBadRequest(IMError):
    """回调报文格式错误。"""


class IMServiceError(IMError):
    """外部 IM 平台接口调用失败（系统错误，快速失败）。"""


def get_im_conf(key):
    """读取 IM 配置项：优先 app.config（conf），兼容同名环境变量；缺失显式抛错。"""
    value = conf.get(key)
    if not value:
        value = os.getenv(key)
    if not value:
        raise IMConfigError('IM 集成配置缺失：%s 未配置（请在 config.py 或环境变量中设置）' % key)
    return str(value)


def _validate_aes_key(encoding_aes_key, key_name):
    """校验 EncodingAESKey：43 位 base64（补 '=' 后解码应为 32 字节）。"""
    raw = str(encoding_aes_key or '')
    if len(raw) != 43:
        raise IMConfigError('%s 长度必须为 43 位（EncodingAESKey）' % key_name)
    try:
        decoded = base64.b64decode(raw + '=')
    except (binascii.Error, ValueError) as e:
        raise IMConfigError('%s 不是合法 base64：%s' % (key_name, e)) from e
    if len(decoded) != 32:
        raise IMConfigError('%s 解码后必须为 32 字节 AES 密钥' % key_name)


# ---------------- 微信公众号 ----------------

def get_wechat_conf(require=('token', 'encoding_aes_key', 'app_id')):
    """读取公众号配置：WECHAT_TOKEN / WECHAT_ENCODING_AES_KEY / WECHAT_APPID（+ WECHAT_APPSECRET）。"""
    keys = {
        'token': 'WECHAT_TOKEN',
        'encoding_aes_key': 'WECHAT_ENCODING_AES_KEY',
        'app_id': 'WECHAT_APPID',
        'app_secret': 'WECHAT_APPSECRET',
    }
    cfg = {}
    for name in require:
        if name not in keys:
            raise IMConfigError('未知公众号配置项: %s' % name)
        cfg[name] = get_im_conf(keys[name])
    return cfg


def wechat_signature(token, timestamp, nonce):
    """公众号签名：token/timestamp/nonce 字典序排序后拼接做 SHA1。"""
    items = sorted([str(token), str(timestamp), str(nonce)])
    return hashlib.sha1(''.join(items).encode('utf-8')).hexdigest()


def verify_wechat_signature(token, signature, timestamp, nonce):
    """校验公众号 URL 验证/明文回调签名（缺参数直接判失败，不抛配置错）。"""
    if not signature or not timestamp or not nonce:
        return False
    expected = wechat_signature(token, timestamp, nonce)
    return hmac.compare_digest(expected, str(signature))


def build_wechat_crypto(token, encoding_aes_key, app_id):
    """构造 wechatpy.crypto.WeChatCrypto（参数缺失/非法显式报错）。"""
    if not token:
        raise IMConfigError('WECHAT_TOKEN 未配置')
    if not app_id:
        raise IMConfigError('WECHAT_APPID 未配置')
    _validate_aes_key(encoding_aes_key, 'WECHAT_ENCODING_AES_KEY')
    from wechatpy.crypto import WeChatCrypto
    return WeChatCrypto(token, encoding_aes_key, app_id)


def decrypt_wechat_message(crypto, xml, signature, timestamp, nonce):
    """解密公众号加密 XML 消息（验签失败抛 IMSignatureError）。"""
    from wechatpy.exceptions import InvalidSignatureException
    try:
        return crypto.decrypt_message(xml, signature, timestamp, nonce)
    except InvalidSignatureException as e:
        raise IMSignatureError('微信公众号消息签名校验失败') from e
    except Exception as e:
        # xmltodict/解密填充等报文级错误统一转 IMBadRequest，避免 500 暴露堆栈
        raise IMBadRequest('微信公众号加密消息解析失败: %s' % e) from e


def encrypt_wechat_message(crypto, xml_or_reply, nonce, timestamp=None):
    """加密公众号被动回复消息，返回加密 XML 信封。"""
    return crypto.encrypt_message(xml_or_reply, nonce, timestamp)


# ---------------- 企业微信 ----------------

def get_wework_conf():
    """读取企业微信配置：WEWORK_TOKEN / WEWORK_ENCODING_AES_KEY / WEWORK_CORPID。"""
    return {
        'token': get_im_conf('WEWORK_TOKEN'),
        'encoding_aes_key': get_im_conf('WEWORK_ENCODING_AES_KEY'),
        'corp_id': get_im_conf('WEWORK_CORPID'),
    }


def build_wework_crypto(token, encoding_aes_key, corp_id):
    """构造企业微信加解密器（wechatpy 自带 WXBizMsgCrypt 等价实现）。"""
    if not token:
        raise IMConfigError('WEWORK_TOKEN 未配置')
    if not corp_id:
        raise IMConfigError('WEWORK_CORPID 未配置')
    _validate_aes_key(encoding_aes_key, 'WEWORK_ENCODING_AES_KEY')
    from wechatpy.enterprise.crypto import WeChatCrypto
    return WeChatCrypto(token, encoding_aes_key, corp_id)


def verify_wework_url(crypto, signature, timestamp, nonce, echostr):
    """企业微信 GET URL 验证：验签并解密 echostr，返回明文。"""
    from wechatpy.exceptions import InvalidSignatureException
    if not echostr:
        raise IMBadRequest('企业微信回调缺少 echostr')
    try:
        return crypto.check_signature(signature, timestamp, nonce, echostr)
    except InvalidSignatureException as e:
        raise IMSignatureError('企业微信 URL 验证签名失败') from e


def decrypt_wework_message(crypto, xml, signature, timestamp, nonce):
    """解密企业微信加密 XML 消息（WXBizMsgCrypt）。"""
    from wechatpy.exceptions import InvalidSignatureException
    try:
        return crypto.decrypt_message(xml, signature, timestamp, nonce)
    except InvalidSignatureException as e:
        raise IMSignatureError('企业微信消息签名校验失败') from e
    except Exception as e:
        raise IMBadRequest('企业微信加密消息解析失败: %s' % e) from e


def encrypt_wework_message(crypto, xml_or_reply, nonce, timestamp=None):
    """加密企业微信被动回复消息，返回加密 XML 信封。"""
    return crypto.encrypt_message(xml_or_reply, nonce, timestamp)


# ---------------- 钉钉 ----------------

def get_dingtalk_conf():
    """读取钉钉机器人回调配置：DINGTALK_APP_SECRET（加签密钥）。"""
    return {
        'app_secret': get_im_conf('DINGTALK_APP_SECRET'),
    }


def dingtalk_signature(timestamp, app_secret):
    """钉钉加签：base64(HMAC-SHA256(timestamp + "\\n" + secret, secret))（标准库实现）。"""
    string_to_sign = '%s\n%s' % (timestamp, app_secret)
    digest = hmac.new(str(app_secret).encode('utf-8'), string_to_sign.encode('utf-8'),
                      hashlib.sha256).digest()
    return base64.b64encode(digest).decode('utf-8')


def verify_dingtalk_signature(timestamp, sign, app_secret):
    """校验钉钉回调请求头 timestamp/sign。"""
    if not timestamp or not sign or not app_secret:
        return False
    expected = dingtalk_signature(timestamp, app_secret)
    return hmac.compare_digest(expected, str(sign))
