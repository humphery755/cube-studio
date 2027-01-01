# Authentik 统一认证：auth_user_oauth JIT 供给覆写——
# email 复用防重复建号 + groups claim 角色映射（每次登录对齐 AUTH_ROLE_MAP）。
import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from myapp import app, db


class OauthUserInfoTest(unittest.TestCase):
    """MyappSecurityManager.auth_user_oauth 覆写行为契约。"""

    def setUp(self):
        from myapp.security import MyappSecurityManager
        self.sm = MyappSecurityManager(app.appbuilder)

    def tearDown(self):
        db.session.rollback()

    def _make_user(self, username, email, roles):
        from myapp.security import MyUser
        self._cleanup(username)  # 幂等：清掉上一轮失败残留
        user = MyUser(username=username, email=email, active=True,
                      first_name=username, last_name=username)
        user.roles = roles
        db.session.add(user)
        db.session.commit()
        return user

    def _cleanup(self, username):
        from myapp.security import MyUser
        user = db.session.query(MyUser).filter(MyUser.username == username).first()
        if user is not None:
            db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'),
                               {'uid': user.id})
            db.session.query(MyUser).filter(MyUser.id == user.id).delete()
            db.session.commit()

    def _role(self, name):
        from flask_appbuilder.security.sqla.models import Role
        role = db.session.query(Role).filter_by(name=name).first()
        return role

    def test_new_user_created_by_email_and_role_mapped(self):
        # 复用平台既有 auth_user_remote_org_user 建号，username=email，roles 追加 Admin
        info = {'email': 'new-oauth@example.com', 'groups': ['cube-admin']}
        with app.app_context():
            with mock.patch.object(self.sm, 'find_user', return_value=None):
                with mock.patch.object(self.sm, 'auth_user_remote_org_user') as mock_remote:
                    role_mock = mock.Mock()
                    role_mock.name = 'Admin'
                    with mock.patch.object(self.sm, 'find_role', return_value=role_mock):
                        fake_user = mock.MagicMock()
                        fake_user.roles = []
                        mock_remote.return_value = fake_user
                        result = self.sm.auth_user_oauth(info)
        self.assertIs(result, fake_user)
        mock_remote.assert_called_once()
        kwargs = mock_remote.call_args[1]
        self.assertEqual(kwargs['username'], 'new-oauth@example.com')
        self.assertEqual(kwargs['email'], 'new-oauth@example.com')
        self.assertEqual([r.name for r in fake_user.roles], ['Admin'])

    def test_existing_user_reused_without_role_change(self):
        # 复用行不因 groups claim 缺 cube-admin 而降级，也不额外加角色
        from myapp.security import MyUser
        gamma = self._role('Gamma')
        user = self._make_user('u-oauth-keep', 'u-oauth-keep@example.com', [gamma])
        try:
            with app.app_context():
                result = self.sm.auth_user_oauth({'email': 'u-oauth-keep@example.com'})
                self.assertEqual(result.id, user.id)
                db.session.expire_all()
                fresh = db.session.query(MyUser).filter_by(email='u-oauth-keep@example.com').first()
                self.assertEqual([r.name for r in fresh.roles], ['Gamma'])
        finally:
            self._cleanup('u-oauth-keep')

    def test_existing_admin_demoted_when_claim_absent(self):
        # 设计 §7.1「否则 Gamma」：既有 Admin 用户、userinfo 无 groups（不含 cube-admin）
        # → 映射角色 Admin 被移除（AUTH_ROLE_MAP 外的角色不受影响）
        from myapp.security import MyUser
        admin = self._role('Admin')
        user = self._make_user('u-oauth-admin', 'u-oauth-admin@example.com', [admin])
        try:
            with app.app_context():
                result = self.sm.auth_user_oauth({'email': 'u-oauth-admin@example.com'})
                self.assertEqual(result.id, user.id)
                db.session.expire_all()
                fresh = db.session.query(MyUser).filter_by(email='u-oauth-admin@example.com').first()
                self.assertEqual([r.name for r in fresh.roles], [])
        finally:
            self._cleanup('u-oauth-admin')

    def test_existing_user_promoted_when_claim_present(self):
        # 存量 Gamma 用户加入 cube-admin 组后重登 → 授予 Admin（每次登录对齐）
        from myapp.security import MyUser
        gamma = self._role('Gamma')
        user = self._make_user('u-oauth-promo', 'u-oauth-promo@example.com', [gamma])
        try:
            with app.app_context():
                result = self.sm.auth_user_oauth(
                    {'email': 'u-oauth-promo@example.com', 'groups': ['cube-admin']})
                self.assertEqual(result.id, user.id)
                db.session.expire_all()
                fresh = db.session.query(MyUser).filter_by(email='u-oauth-promo@example.com').first()
                self.assertEqual(sorted(r.name for r in fresh.roles), ['Admin', 'Gamma'])
        finally:
            self._cleanup('u-oauth-promo')

    def test_missing_email_raises(self):
        with app.app_context():
            with self.assertRaises(ValueError):
                self.sm.auth_user_oauth({})

    def test_org_claim_passed_to_remote_org_user(self):
        info = {'email': 'org-oauth@example.com', 'org': '交付部'}
        with app.app_context():
            with mock.patch.object(self.sm, 'find_user', return_value=None):
                with mock.patch.object(self.sm, 'auth_user_remote_org_user') as mock_remote:
                    fake_user = mock.MagicMock()
                    fake_user.roles = []
                    mock_remote.return_value = fake_user
                    self.sm.auth_user_oauth(info)
        self.assertEqual(mock_remote.call_args[1]['org_name'], '交付部')

    def test_oauth_userinfo_authentik_fetches_email_and_groups(self):
        # FAB 默认 get_oauth_user_info 对未知 provider 返回 {}——authentik 必须真实取 userinfo；
        # OIDC 无 api_base_url：userinfo 端点来自 server_metadata，Bearer token 直接 GET
        from myapp.security import MyappSecurityManager
        sm = MyappSecurityManager(app.appbuilder)
        remote = mock.Mock()
        remote.server_metadata = {'userinfo_endpoint': 'http://ak.test/application/o/userinfo/'}
        sm.oauth_remotes = {'authentik': remote}
        userinfo_resp = mock.Mock()
        userinfo_resp.json.return_value = {'email': 'u@example.com',
                                          'groups': ['cube-admin'], 'org': '交付部'}
        with app.app_context():
            with mock.patch('requests.get', return_value=userinfo_resp) as mock_get:
                result = sm.get_oauth_user_info('authentik', {'access_token': 'tok-1'})
        mock_get.assert_called_once_with(
            'http://ak.test/application/o/userinfo/',
            headers={'Authorization': 'Bearer tok-1'}, timeout=15)
        self.assertEqual(result['email'], 'u@example.com')
        self.assertEqual(result['groups'], ['cube-admin'])

    def test_oauth_userinfo_other_providers_fallback_to_fab(self):
        from myapp.security import MyappSecurityManager
        sm = MyappSecurityManager(app.appbuilder)
        sm.oauth_remotes = {}
        with app.app_context():
            result = sm.get_oauth_user_info('unknown-provider', {})
        self.assertEqual(result, {})


    def test_set_oauth_session_stores_logout_context(self):
        # 回调时保存 id_token + end_session_endpoint——登出跳 IdP 用（登出时不再拉 discovery）
        from flask import session
        from myapp.security import MyappSecurityManager
        sm = MyappSecurityManager(app.appbuilder)
        remote = mock.Mock()
        remote.server_metadata = {
            'end_session_endpoint': 'http://ak.test/application/o/cube-studio/end-session/'}
        sm.oauth_remotes = {'authentik': remote}
        with app.test_request_context():
            sm.set_oauth_session('authentik', {'access_token': 'at-1', 'id_token': 'idt-1'})
            self.assertEqual(session['oauth_logout'], {
                'id_token': 'idt-1',
                'end_session': 'http://ak.test/application/o/cube-studio/end-session/'})

    def test_set_oauth_session_missing_id_token_raises(self):
        from myapp.security import MyappSecurityManager
        sm = MyappSecurityManager(app.appbuilder)
        remote = mock.Mock()
        remote.server_metadata = {
            'end_session_endpoint': 'http://ak.test/application/o/cube-studio/end-session/'}
        sm.oauth_remotes = {'authentik': remote}
        with app.test_request_context():
            with self.assertRaises(RuntimeError) as ctx:
                sm.set_oauth_session('authentik', {'access_token': 'at-1'})
        self.assertIn('id_token', str(ctx.exception))

    def test_set_oauth_session_missing_end_session_endpoint_raises(self):
        from myapp.security import MyappSecurityManager
        sm = MyappSecurityManager(app.appbuilder)
        remote = mock.Mock()
        remote.server_metadata = {'userinfo_endpoint': 'http://ak.test/u'}
        sm.oauth_remotes = {'authentik': remote}
        with app.test_request_context():
            with self.assertRaises(RuntimeError) as ctx:
                sm.set_oauth_session('authentik', {'access_token': 'at-1', 'id_token': 'idt-1'})
        self.assertIn('end_session_endpoint', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
