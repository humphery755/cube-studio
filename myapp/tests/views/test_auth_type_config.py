# G1-3 企业账号体系对接（环境受限档）：AUTH_TYPE 配置化解除 AUTH_DB 硬限制，
# register_views 对 OID/LDAP/REMOTE_USER 走 FAB 标准初始化路径不再 RuntimeError。
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from unittest import mock
from flask_appbuilder.security.manager import AUTH_DB, AUTH_LDAP, AUTH_REMOTE_USER, AUTH_OID


class TestAuthTypeConfig(unittest.TestCase):
    """config 层：AUTH_TYPE 配置化（env 名称字符串 → FAB 常量）。"""

    def test_default_is_auth_db(self):
        # .env.local 可能设置 AUTH_TYPE（如 AUTH_OAUTH）：默认值断言须隔离环境变量后重载 config，
        # 不能读启动时快照的 conf（那是运行环境注入的值，不是默认值）
        import importlib
        import myapp.config as cfg
        with mock.patch.dict(os.environ):
            os.environ.pop('AUTH_TYPE', None)
            cfg = importlib.reload(cfg)
            self.assertEqual(cfg.AUTH_TYPE, AUTH_DB)
        importlib.reload(cfg)

    def test_mapping_recognizes_ldap_constant(self):
        from flask_appbuilder.security.manager import AUTH_LDAP as LDAP
        self.assertEqual(LDAP, AUTH_LDAP)

    def test_config_mapping_includes_three_branches(self):
        import myapp.config as cfg
        self.assertTrue(hasattr(cfg, 'AUTH_TYPE'))
        # 保证三个分支常量都进入映射逻辑（缺省 AUTH_DB，读到名称再 get 到常量）
        for name, const in [('AUTH_LDAP', AUTH_LDAP), ('AUTH_REMOTE_USER', AUTH_REMOTE_USER), ('AUTH_OID', AUTH_OID)]:
            self.assertEqual(cfg.AUTH_TYPE_MAP[name], const)
        self.assertEqual(cfg.AUTH_TYPE_MAP['AUTH_DB'], AUTH_DB)


class TestRegisterViewsBranches(unittest.TestCase):
    """register_views：OID/LDAP/REMOTE_USER 三分支可初始化（不放 RuntimeError），并按类型选对 view 类。"""

    def _init_sm(self, auth_type):
        from myapp.security import MyappSecurityManager
        from flask_appbuilder.security.sqla.manager import SecurityManager
        sm = MyappSecurityManager.__new__(MyappSecurityManager)
        sm.security_api = mock.Mock()
        ab = mock.Mock()
        ab.add_api = mock.Mock()
        ab.add_view_no_menu = mock.Mock()
        sm.appbuilder = ab
        # auth_type 是只读 property（从 appbuilder.config 读），按分支打桩返回
        with mock.patch.object(SecurityManager, 'auth_type', new_callable=mock.PropertyMock, return_value=auth_type):
            sm.register_views()          # 不应抛 RuntimeError
        return sm, ab

    def test_ldap_initializes(self):
        from flask_appbuilder.security.views import UserLDAPModelView, AuthLDAPView
        sm, ab = self._init_sm(AUTH_LDAP)
        self.assertIs(sm.user_view, UserLDAPModelView)
        self.assertIsInstance(sm.auth_view, AuthLDAPView)
        ab.add_view_no_menu.assert_called()

    def test_remote_user_initializes(self):
        from flask_appbuilder.security.views import UserRemoteUserModelView, AuthRemoteUserView
        sm, _ = self._init_sm(AUTH_REMOTE_USER)
        self.assertIs(sm.user_view, UserRemoteUserModelView)
        self.assertIsInstance(sm.auth_view, AuthRemoteUserView)

    def test_oid_initializes(self):
        from flask_appbuilder.security.views import UserOIDModelView, AuthOIDView
        sm, _ = self._init_sm(AUTH_OID)
        self.assertIs(sm.user_view, UserOIDModelView)
        self.assertIsInstance(sm.auth_view, AuthOIDView)

    def test_db_still_uses_custom_view(self):
        from myapp.security import MyUserRemoteUserModelView
        from myapp.project import Myauthdbview
        sm, _ = self._init_sm(AUTH_DB)
        self.assertIs(sm.user_view, MyUserRemoteUserModelView)
        self.assertIsInstance(sm.auth_view, Myauthdbview)


if __name__ == '__main__':
    unittest.main()