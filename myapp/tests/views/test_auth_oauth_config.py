# Authentik 统一认证（环境受限档）：AUTH_OAUTH 配置块——OAUTH_PROVIDERS/AUTH_ROLE_MAP/AUTHENTIK env 键。
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from myapp import app, conf


class AuthOauthConfigTest(unittest.TestCase):
    """config 层：Authentik OIDC 接入所需配置键齐备且形状正确。"""

    def test_oauth_providers_authentik_entry_shape(self):
        providers = conf.get('OAUTH_PROVIDERS')
        self.assertTrue(isinstance(providers, list) and providers, 'OAUTH_PROVIDERS 应为非空列表')
        entry = providers[0]
        self.assertEqual(entry['name'], 'authentik')
        remote = entry['remote_app']
        for key in ('server_metadata_url', 'client_id', 'client_secret', 'scope'):
            self.assertIn(key, remote)
        self.assertEqual(remote['scope'], 'openid profile email groups')
        self.assertEqual(remote['client_kwargs']['code_challenge_method'], 'S256')

    def test_auth_role_map_default_cube_admin(self):
        self.assertEqual(conf.get('AUTH_ROLE_MAP'), {'cube-admin': 'Admin'})

    def test_authentik_env_keys_registered(self):
        for key in ('AUTHENTIK_BASE_URL', 'AUTHENTIK_API_TOKEN'):
            self.assertIn(key, conf, 'config 缺 %s 键' % key)

    def test_authlib_installed(self):
        from authlib.integrations.flask_client import OAuth  # noqa: F401


if __name__ == '__main__':
    unittest.main()
