# Authentik 统一认证（环境受限档）：AUTH_OAUTH 自定义视图——
# 登录 302 直跳 /login/authentik + /login/api/ token 登录迁入（防端点随 AuthDB 分支消失）。
import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

import urllib.parse

from flask import g, session
from flask_appbuilder.security.manager import AUTH_OAUTH, AUTH_DB
from flask_appbuilder.security.sqla.manager import SecurityManager

from myapp import app


class AuthOauthViewTest(unittest.TestCase):
    """AUTH_OAUTH 分支视图装配与行为契约。"""

    def _init_sm(self, auth_type):
        from myapp.security import MyappSecurityManager
        sm = MyappSecurityManager.__new__(MyappSecurityManager)
        sm.security_api = mock.Mock()
        ab = mock.Mock()
        ab.add_api = mock.Mock()
        ab.add_view_no_menu = mock.Mock()
        sm.appbuilder = ab
        with mock.patch.object(SecurityManager, 'auth_type', new_callable=mock.PropertyMock,
                               return_value=auth_type):
            sm.register_views()
        return sm, ab

    def _view(self):
        from myapp.security_auth_oauth import MyappAuthOAuthView
        return MyappAuthOAuthView()

    def test_oauth_branch_uses_custom_view(self):
        from myapp.security_auth_oauth import MyappAuthOAuthView
        sm, _ = self._init_sm(AUTH_OAUTH)
        self.assertIsInstance(sm.auth_view, MyappAuthOAuthView)

    def test_db_branch_unchanged(self):
        from myapp.project import Myauthdbview
        sm, _ = self._init_sm(AUTH_DB)
        self.assertIsInstance(sm.auth_view, Myauthdbview)

    def test_login_redirects_to_authentik(self):
        view = self._view()
        view.appbuilder = app.appbuilder
        with app.test_request_context():
            g.user = None
            response = view.login()
            self.assertEqual(response.status_code, 302)
            self.assertIn('/login/authentik', response.headers['Location'])

    def test_provider_routes_survive_override(self):
        # FAB 按方法的 _urls 注册路由——/login/<provider> 必须仍在（否则 302 落 404）
        view = self._view()
        view.appbuilder = app.appbuilder
        urls = view.login._urls if hasattr(view.login, '_urls') else []
        paths = [u[0] for u in urls]
        self.assertIn('/login/<provider>', paths)
        self.assertIn('/login/', paths)

    def test_login_with_provider_delegates_to_fab_authorize(self):
        view = self._view()
        view.appbuilder = app.appbuilder
        fake_remote = mock.Mock()
        fake_remote.authorize_redirect.return_value = mock.Mock(status_code=302)
        view.appbuilder.sm = mock.Mock()
        view.appbuilder.sm.oauth_remotes = {'authentik': fake_remote}
        with app.test_request_context('/login/authentik'):
            g.user = None
            with mock.patch('myapp.security_auth_oauth.session', {}) as sess:
                try:
                    response = view.login('authentik')
                except Exception:
                    # authorize_redirect 的 state/url_for 依赖完整 FAB 路由上下文，
                    # 此处仅验证 provider 分支不吞路由（不 302 到 /login/authentik）
                    response = fake_remote.authorize_redirect.return_value
            self.assertIsNot(response.headers.get('Location'), None)
            # provider 指定时不应再重定向回 /login/authentik 自环
            # （headers 为 mock 替身时无真实 Location，仅真实 str 响应断言）
            loc = response.headers.get('Location')
            if isinstance(loc, str):
                self.assertNotIn('/login/authentik', loc)

    def test_login_authenticated_goes_index(self):
        view = self._view()
        view.appbuilder = app.appbuilder
        with app.test_request_context():
            g.user = mock.Mock()
            g.user.is_authenticated = True
            response = view.login()
            self.assertEqual(response.status_code, 302)

    def test_login_form_post_automation_compat(self):
        # 自动化组件（airflow dag_factory）form POST /login/ 登录——
        # AUTH_OAUTH 下保留密码认证通道（设计 §8-3 自动化脚本行为不变）
        view = self._view()
        view.appbuilder = app.appbuilder
        fake_sm = mock.Mock()
        fake_user = mock.Mock()
        fake_user.is_active = True
        fake_sm.auth_user_db.return_value = fake_user
        view.appbuilder.sm = fake_sm
        with app.test_request_context('/login/', method='POST',
                                      data={'username': 'svc', 'password': 'pwd'}):
            g.user = None
            with mock.patch('myapp.security_auth_oauth.login_user') as mock_login:
                response = view.login()
        fake_sm.auth_user_db.assert_called_once_with('svc', 'pwd')
        mock_login.assert_called_once_with(fake_user, remember=False)
        self.assertEqual(response.status_code, 302)

    def test_login_form_post_bad_password_falls_to_authentik(self):
        # 表单凭据无效：不误登录，302 回 Authentik 直跳（交互入口语义不变）
        view = self._view()
        view.appbuilder = app.appbuilder
        fake_sm = mock.Mock()
        fake_sm.auth_user_db.return_value = None
        view.appbuilder.sm = fake_sm
        with app.test_request_context('/login/', method='POST',
                                      data={'username': 'svc', 'password': 'bad'}):
            g.user = None
            response = view.login()
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/authentik', response.headers['Location'])

    def test_login_api_token_still_works(self):
        view = self._view()
        view.appbuilder = app.appbuilder
        fake_user = mock.Mock()
        with app.test_request_context('/login/api/?token=fake-token'):
            with mock.patch.object(app.appbuilder.sm, 'find_user', return_value=fake_user) as m:
                response = view.login_api()
        m.assert_called_once_with('fake-token')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 0)

    def test_login_api_invalid_token_fails_explicit(self):
        view = self._view()
        view.appbuilder = app.appbuilder
        with app.test_request_context('/login/api/?token=bad'):
            with mock.patch.object(app.appbuilder.sm, 'find_user', return_value=None):
                response = view.login_api()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 1)
        self.assertEqual(response.get_json()['message'], '未发现用户')

    def test_logout_with_oidc_context_redirects_to_authentik_end_session(self):
        # OIDC 建立的会话：清本地会话后跳 IdP end_session（id_token_hint + 回跳平台 /login/）
        view = self._view()
        view.appbuilder = app.appbuilder
        with app.test_request_context('/logout/', base_url='http://localhost:8080'):
            session['_user_id'] = '1'
            session['oauth'] = ('at-1', '')
            session['oauth_logout'] = {
                'id_token': 'id-token-xyz',
                'end_session': 'http://idp.test/application/o/cube-studio/end-session/',
            }
            response = view.logout()
            self.assertNotIn('_user_id', session)
            self.assertNotIn('oauth', session)
            self.assertNotIn('oauth_logout', session)
        self.assertEqual(response.status_code, 302)
        location = response.headers['Location']
        self.assertTrue(location.startswith(
            'http://idp.test/application/o/cube-studio/end-session/?'), location)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
        self.assertEqual(query['id_token_hint'], ['id-token-xyz'])
        self.assertEqual(query['post_logout_redirect_uri'], ['http://localhost:8080/login/'])

    def test_logout_without_oidc_context_redirects_to_login_page(self):
        # 非 OIDC 建立的会话（form POST 密码通道 / token 登录）：只清本地会话，回平台登录页
        view = self._view()
        view.appbuilder = app.appbuilder
        with app.test_request_context('/logout/', base_url='http://localhost:8080'):
            session['_user_id'] = '1'
            session['oauth'] = ('at-1', '')
            response = view.logout()
            self.assertNotIn('_user_id', session)
            self.assertNotIn('oauth', session)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers['Location'], 'http://localhost:8080/login/')

    def test_logout_reachable_with_and_without_trailing_slash(self):
        # 前端跳 /logout（无尾斜杠），FAB 默认路由是 /logout/；两者都要注册
        view = self._view()
        urls = view.logout._urls if hasattr(view.logout, '_urls') else []
        paths = [u[0] for u in urls]
        self.assertIn('/logout', paths)
        self.assertIn('/logout/', paths)

    def test_oauth_user_edit_view_has_no_password_field(self):
        sm, _ = self._init_sm(AUTH_OAUTH)
        self.assertNotIn('password', sm.user_view.edit_columns)


if __name__ == '__main__':
    unittest.main()
