"""RSA2048 RS256 JWK 生成/解析（与官方文档 jwcrypto.jwk.JWK.generate 输出结构兼容）。

使用 cryptography（Apache-2.0/BSD）+ PyJWT（MIT），避免运行时引入 LGPL 的 jwcrypto；
输出 JWK 字段与 jwcrypto 一致：公钥 {alg,e,kid,kty,n}，私钥额外含 {d,dp,dq,p,q,qi}。
"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

try:
    import jwt as pyjwt
except ImportError:  # pragma: no cover - requirements 缺失属于部署错误
    pyjwt = None


def _b64u_uint(value):
    length = max(1, (value.bit_length() + 7) // 8)
    raw = value.to_bytes(length, 'big')
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _b64u_to_uint(text):
    padded = text + '=' * (-len(text) % 4)
    return int.from_bytes(base64.urlsafe_b64decode(padded.encode('ascii')), 'big')


def _public_numbers_from_jwk(jwk):
    return rsa.RSAPublicNumbers(_b64u_to_uint(jwk['e']), _b64u_to_uint(jwk['n']))


def generate_rsa_jwk_pair(kid, size=2048):
    """生成 RSA JWK 公私钥 dict（alg=RS256，kid=服务英文名）。"""
    if not kid:
        raise ValueError('JWT kid（服务英文名）不能为空')
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=size)
    numbers = private_key.private_numbers()
    pub = numbers.public_numbers
    public_jwk = {
        'alg': 'RS256',
        'e': _b64u_uint(pub.e),
        'kid': kid,
        'kty': 'RSA',
        'n': _b64u_uint(pub.n),
    }
    private_jwk = {
        'alg': 'RS256',
        'd': _b64u_uint(numbers.d),
        'dp': _b64u_uint(numbers.dmp1),
        'dq': _b64u_uint(numbers.dmq1),
        'e': _b64u_uint(pub.e),
        'kid': kid,
        'kty': 'RSA',
        'n': _b64u_uint(pub.n),
        'p': _b64u_uint(numbers.p),
        'q': _b64u_uint(numbers.q),
        'qi': _b64u_uint(numbers.iqmp),
    }
    return public_jwk, private_jwk


def public_jwk_to_pem(public_jwk):
    key = _public_numbers_from_jwk(public_jwk).public_key()
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def private_jwk_to_pem(private_jwk):
    public_numbers = _public_numbers_from_jwk(private_jwk)
    numbers = rsa.RSAPrivateNumbers(
        p=_b64u_to_uint(private_jwk['p']),
        q=_b64u_to_uint(private_jwk['q']),
        d=_b64u_to_uint(private_jwk['d']),
        dmp1=_b64u_to_uint(private_jwk['dp']),
        dmq1=_b64u_to_uint(private_jwk['dq']),
        iqmp=_b64u_to_uint(private_jwk['qi']),
        public_numbers=public_numbers,
    )
    key = numbers.private_key()
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def sign_jwt(private_jwk, claims):
    """用服务私钥签发 RS256 token（header.kid=服务英文名）。"""
    if pyjwt is None:
        raise RuntimeError('PyJWT 未安装，无法签发 JWT')
    headers = {'kid': private_jwk.get('kid')}
    return pyjwt.encode(claims, private_jwk_to_pem(private_jwk), algorithm='RS256', headers=headers)


def verify_jwt(public_jwk, token):
    """用服务公钥本地校验 token，返回 claims；校验失败抛 PyJWT 异常。"""
    if pyjwt is None:
        raise RuntimeError('PyJWT 未安装，无法校验 JWT')
    return pyjwt.decode(token, public_jwk_to_pem(public_jwk), algorithms=['RS256'])
