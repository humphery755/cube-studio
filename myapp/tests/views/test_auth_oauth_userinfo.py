# Authentik 统一认证（环境受限档）：auth_user_oauth JIT 供给覆写——
# email 复用防误降级 + groups claim 角色映射（仅新建行施加）。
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
        info = {'email': 'new-oauth@tydic.com', 'groups': ['cube-admin']}
        with app.app_context():
            with mock.patch.object(self.sm, 'find_user', return_value=None):
                with mock.patch.object(self.sm, 'auth_user_remote_org_user') as mock_remote:
                    role_mock = mock.Mock()
                    role_mock.name = 'Admin'
                    with mock.patch.object(self.sm, 'find_role', return_value=role_mock):
                        fake_user = mock.Mock()
                        fake_user.roles = []
                        mock_remote.return_value = fake_user
                        result = self.sm.auth_user_oauth(info)
        self.assertIs(result, fake_user)
        mock_remote.assert_called_once()
        kwargs = mock_remote.call_args[1]
        self.assertEqual(kwargs['username'], 'new-oauth@tydic.com')
        self.assertEqual(kwargs['email'], 'new-oauth@tydic.com')
        self.assertEqual([r.name for r in fake_user.roles], ['Admin'])

    def test_existing_user_reused_without_role_change(self):
        # 复用行不因 groups claim 缺 cube-admin 而降级，也不额外加角色
        from myapp.security import MyUser
        gamma = self._role('Gamma')
        user = self._make_user('u-oauth-keep', 'u-oauth-keep@tydic.com', [gamma])
        try:
            with app.app_context():
                result = self.sm.auth_user_oauth({'email': 'u-oauth-keep@tydic.com'})
            db.session.expire_all()
            fresh = db.session.query(MyUser).filter_by(id=result.id).first()
            self.assertEqual([r.name for r in fresh.roles], ['Gamma'])
        finally:
            self._cleanup('u-oauth-keep')

    def test_existing_admin_kept_when_claim_absent(self):
        # 既有 Admin 用户、userinfo 无 groups → roles 保持 Admin
        from myapp.security import MyUser
        admin = self._role('Admin')
        user = self._make_user('u-oauth-admin', 'u-oauth-admin@tydic.com', [admin])
        try:
            with app.app_context():
                result = self.sm.auth_user_oauth({'email': 'u-oauth-admin@tydic.com'})
            db.session.expire_all()
            fresh = db.session.query(MyUser).filter_by(id=result.id).first()
            self.assertEqual([r.name for r in fresh.roles], ['Admin'])
        finally:
            self._cleanup('u-oauth-admin')

    def test_missing_email_raises(self):
        with app.app_context():
            with self.assertRaises(ValueError):
                self.sm.auth_user_oauth({})

    def test_org_claim_passed_to_remote_org_user(self):
        info = {'email': 'org-oauth@tydic.com', 'org': '交付部'}
        with app.app_context():
            with mock.patch.object(self.sm, 'find_user', return_value=None):
                with mock.patch.object(self.sm, 'auth_user_remote_org_user') as mock_remote:
                    fake_user = mock.Mock()
                    fake_user.roles = []
                    mock_remote.return_value = fake_user
                    self.sm.auth_user_oauth(info)
        self.assertEqual(mock_remote.call_args[1]['org_name'], '交付部')


if __name__ == '__main__':
    unittest.main()
