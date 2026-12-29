# Label Studio IdP bootstrap 脚本测试（环境受限档）：幂等写入契约、显式错误语义。
import importlib.util
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', '..', '..', 'install', 'kubernetes', 'label-studio', 'bootstrap_idp.py')


def load_module():
    spec = importlib.util.spec_from_file_location('bootstrap_idp', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _resp(status_code=200, json_data=None):
    r = mock.Mock()
    r.status_code = status_code
    r.json.return_value = json_data or {}
    r.text = ''
    return r


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()

    def test_payload_shape_and_secret_only_when_set(self):
        args = mock.Mock(dry_run=False)
        env = {'discovery_url': 'https://auth/.well-known/openid-configuration',
               'client_id': 'cid', 'client_secret': 'csecret', 'scim_token': 'stoken'}
        payload = self.mod.build_payload(args, env)
        self.assertEqual(payload['discovery_url'], 'https://auth/.well-known/openid-configuration')
        self.assertEqual(payload['scopes'], 'openid profile email groups')
        self.assertTrue(payload['use_pkce'])
        self.assertEqual(payload['default_role'], 'annotator')
        self.assertTrue(payload['jit_enabled'])
        self.assertEqual(payload['client_secret'], 'csecret')
        self.assertEqual(payload['scim_token'], 'stoken')

    def test_payload_omits_empty_secrets(self):
        args = mock.Mock(dry_run=False)
        env = {'discovery_url': 'https://auth/d', 'client_id': 'cid',
               'client_secret': '', 'scim_token': ''}
        payload = self.mod.build_payload(args, env)
        self.assertNotIn('client_secret', payload)
        self.assertNotIn('scim_token', payload)

    def test_bootstrap_health_then_put_idempotent(self):
        with mock.patch.object(self.mod.requests, 'get', return_value=_resp(200)) as get_mock:
            with mock.patch.object(self.mod.requests, 'put', return_value=_resp(200, {'scim_enabled': True})) as put_mock:
                result = self.mod.bootstrap('http://ls.test', 'admin-token', 1, {'discovery_url': 'd'})
        get_mock.assert_called_once()
        put_mock.assert_called_once()
        url = put_mock.call_args.args[0]
        self.assertEqual(url, 'http://ls.test/api/iam/organizations/1/idp/')
        self.assertEqual(put_mock.call_args.kwargs['headers']['Authorization'], 'Token admin-token')
        self.assertTrue(result['scim_enabled'])

    def test_health_failure_raises_explicit(self):
        with mock.patch.object(self.mod.requests, 'get', return_value=_resp(503)):
            with self.assertRaises(RuntimeError) as ctx:
                self.mod.bootstrap('http://ls.test', 't', 1, {})
        self.assertIn('探活失败', str(ctx.exception))

    def test_put_failure_raises_explicit(self):
        with mock.patch.object(self.mod.requests, 'get', return_value=_resp(200)):
            with mock.patch.object(self.mod.requests, 'put', return_value=_resp(401, {})):
                with self.assertRaises(RuntimeError) as ctx:
                    self.mod.bootstrap('http://ls.test', 't', 1, {})
        self.assertIn('401', str(ctx.exception))

    def test_missing_env_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                self.mod._env('LABEL_STUDIO_URL')

    def test_dry_run_prints_no_network(self):
        with mock.patch.object(self.mod.requests, 'get') as get_mock:
            with mock.patch.object(self.mod.requests, 'put') as put_mock:
                self.mod.bootstrap('http://ls.test', 't', 1, {}, dry_run=True)
        get_mock.assert_not_called()
        put_mock.assert_not_called()


if __name__ == '__main__':
    unittest.main()
