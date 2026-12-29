# Authentik 统一认证（环境受限档）：AUTH_OAUTH 自定义视图——
# 登录 302 直跳 /login/authentik + /login/api/ token 登录迁入（防端点随 AuthDB 分支消失）。
import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from flask import g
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
        from myapp.views.auth_oauth_custom import MyappAuthOAuthView
        return MyappAuthOAuthView()

    def test_oauth_branch_uses_custom_view(self):
        from myapp.views.auth_oauth_custom import MyappAuthOAuthView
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

    def test_login_authenticated_goes_index(self):
        view = self._view()
        view.appbuilder = app.appbuilder
        with app.test_request_context():
            g.user = mock.Mock()
            g.user.is_authenticated = True
            response = view.login()
            self.assertEqual(response.status_code, 302)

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

    def test_oauth_user_edit_view_has_no_password_field(self):
        sm, _ = self._init_sm(AUTH_OAUTH)
        self.assertNotIn('password', sm.user_view.edit_columns)


if __name__ == '__main__':
    unittest.main()
