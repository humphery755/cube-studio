"""G5-1 HTTPS：业务 URL 的 scheme 推导。

平台部署在 istio/traefik 之后时 TLS 在网关终止，后端收到的是 http 请求但网关透传
X-Forwarded-Proto 头；业务 URL（推理服务域名、监控链接等）按该协议生成才能与浏览器
地址栏一致。多级代理时 X-Forwarded-Proto 逗号分隔，最外层协议在最左。
"""
from flask import has_request_context, request


def current_scheme():
    """外层访问协议：优先 X-Forwarded-Proto（网关 TLS 终止），无代理头取请求 scheme，
    无请求上下文（celery 等离线场景）回退 http。"""
    if not has_request_context():
        return 'http'
    forwarded = request.headers.get('X-Forwarded-Proto', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.scheme


def url_prefix():
    """scheme 前缀（含 ://），供 "http://" 硬编码替换点直接拼接。"""
    return current_scheme() + '://'
