# Authentik Provider 幂等配置脚本测试：redirect_uris 登记登出回跳地址（RP-initiated logout）。
import importlib.util
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', '..', '..', 'install', 'authentik', 'setup_providers.py')


def load_module():
    spec = importlib.util.spec_from_file_location('setup_providers', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_api(captured):
    def fake(method, path, body=None, params=None):
        if method == 'GET' and path == '/providers/oauth2/':
            return {'results': []}
        if method == 'GET' and path == '/providers/oauth2/7/':
            return {'client_id': 'cid'}
        if method == 'POST' and path == '/providers/oauth2/':
            captured['body'] = body
            return {'pk': 7}
        raise AssertionError((method, path))
    return fake


class SetupProvidersTest(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()

    def _create_provider(self, *args, **kwargs):
        captured = {}
        with mock.patch.object(self.mod, '_api', side_effect=_fake_api(captured)), \
             mock.patch.object(self.mod, '_flow_pk', return_value='flow-pk'), \
             mock.patch.object(self.mod, '_key_pk', return_value='key-pk'), \
             mock.patch.object(self.mod, '_scope_pks', return_value=['scope-pk']):
            self.mod.ensure_provider(*args, **kwargs)
        return captured['body']

    def test_provider_registers_logout_redirect_uri(self):
        body = self._create_provider(
            'cube-studio', ['http://localhost:8080/oauth-authorized/authentik'],
            ['openid'], logout_redirect_uris=['http://localhost:8080/login/'])
        uris = body['redirect_uris']
        self.assertIn({'matching_mode': 'strict',
                       'url': 'http://localhost:8080/oauth-authorized/authentik'}, uris)
        self.assertIn({'matching_mode': 'strict', 'url': 'http://localhost:8080/login/',
                       'redirect_uri_type': 'logout'}, uris)

    def test_provider_without_logout_uris_has_no_logout_entry(self):
        body = self._create_provider(
            'label-studio', ['http://localhost:8090/oidc/1/callback/'], ['openid'])
        self.assertEqual(body['redirect_uris'],
                         [{'matching_mode': 'strict',
                           'url': 'http://localhost:8090/oidc/1/callback/'}])

    def test_provider_invalidation_flow_slug(self):
        # 平台全量登出要求 provider 的 invalidation_flow 含 User Logout Stage；
        # 未指定时保持 provider 默认 flow（不影响 label-studio）
        captured = {}

        def fake_api(method, path, body=None, params=None):
            if method == 'GET' and path == '/providers/oauth2/':
                return {'results': []}
            if method == 'GET' and path == '/providers/oauth2/7/':
                return {'client_id': 'cid'}
            if method == 'POST' and path == '/providers/oauth2/':
                captured['body'] = body
                return {'pk': 7}
            raise AssertionError((method, path))

        with mock.patch.object(self.mod, '_api', side_effect=fake_api), \
             mock.patch.object(self.mod, '_flow_pk', side_effect=lambda slug=None: slug), \
             mock.patch.object(self.mod, '_key_pk', return_value='key-pk'), \
             mock.patch.object(self.mod, '_scope_pks', return_value=['scope-pk']):
            self.mod.ensure_provider('cube-studio', ['http://cb'], ['openid'],
                                     invalidation_flow=self.mod.FULL_LOGOUT_INVALIDATION_FLOW_SLUG)
            self.assertEqual(captured['body']['invalidation_flow'], 'default-invalidation-flow')
            self.mod.ensure_provider('label-studio', ['http://cb'], ['openid'])
            self.assertEqual(captured['body']['invalidation_flow'],
                             'default-provider-invalidation-flow')

    def test_derive_logout_redirect_from_cube_redirect(self):
        self.assertEqual(
            self.mod.derive_logout_redirect('http://localhost:8080/oauth-authorized/authentik'),
            'http://localhost:8080/login/')

    def test_derive_logout_redirect_rejects_unrecognized_callback(self):
        with self.assertRaises(RuntimeError):
            self.mod.derive_logout_redirect('http://localhost:8080/callback')


if __name__ == '__main__':
    unittest.main()
