"""G5-1 业务 URL scheme 推导测试：http/https 请求与网关 TLS 终止（X-Forwarded-Proto）场景。

覆盖：
- 普通请求（无代理头）取请求自身 scheme；
- istio/traefik TLS 终止后透传 X-Forwarded-Proto 时取代理协议；
- 多级代理逗号分隔取最外层；无请求上下文回退 http。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import Flask

from myapp.utils.url_scheme import current_scheme, url_prefix

app = Flask(__name__)


class CurrentSchemeTest(unittest.TestCase):
    def test_plain_http_request(self):
        with app.test_request_context('/', base_url='http://platform.example.com'):
            self.assertEqual(current_scheme(), 'http')
            self.assertEqual(url_prefix(), 'http://')

    def test_https_request(self):
        with app.test_request_context('/', base_url='https://platform.example.com'):
            self.assertEqual(current_scheme(), 'https')
            self.assertEqual(url_prefix(), 'https://')

    def test_forwarded_proto_https_behind_gateway(self):
        # istio/traefik TLS 终止后以 http 转发，但透传 X-Forwarded-Proto: https
        with app.test_request_context('/', base_url='http://platform.example.com',
                                      headers={'X-Forwarded-Proto': 'https'}):
            self.assertEqual(current_scheme(), 'https')

    def test_forwarded_proto_multi_hop_takes_outermost(self):
        with app.test_request_context('/', base_url='http://platform.example.com',
                                      headers={'X-Forwarded-Proto': 'https, http'}):
            self.assertEqual(current_scheme(), 'https')

    def test_forwarded_proto_http_beats_https_self_scheme(self):
        # 反代明确说外层是 http（如本地 frp 穿透）时，不因本机 https 而误判
        with app.test_request_context('/', base_url='https://platform.example.com',
                                      headers={'X-Forwarded-Proto': 'http'}):
            self.assertEqual(current_scheme(), 'http')

    def test_no_request_context_falls_back_to_http(self):
        self.assertEqual(current_scheme(), 'http')

    def test_url_prefix_joins_host(self):
        with app.test_request_context('/', base_url='https://platform.example.com'):
            self.assertEqual(url_prefix() + 'svc.example.com:8080/v1', 'https://svc.example.com:8080/v1')


if __name__ == '__main__':
    unittest.main()