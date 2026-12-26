# G1-2 强密码与登录防护：密码强度校验、连续失败锁定、移除明文 print 与 password 列暴露
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from unittest import mock
from myapp import app


class TestPasswordStrength(unittest.TestCase):
    """密码策略 validators：≥8 位 + 至少两类字符。"""

    def _validate(self, pwd):
        from myapp.security import validate_password_strength
        return validate_password_strength(pwd)

    def test_short_rejected(self):
        self.assertNotEqual(self._validate('Ab1!'), '')   # 4 位，过短

    def test_single_char_class_rejected(self):
        # 8 位但全小写，字符类别不达标
        self.assertNotEqual(self._validate('abcdefgh'), '')

    def test_two_classes_accepted(self):
        # 8 位 小写+数字
        self.assertEqual(self._validate('abcd1234'), '')

    def test_three_classes_accepted(self):
        self.assertEqual(self._validate('Abcd1234'), '')

    def test_include_special_accepted(self):
        self.assertEqual(self._validate('abcd12!@'), '')

    def test_none_rejected(self):
        self.assertNotEqual(self._validate(None), '')

    def test_wtforms_validator_raises(self):
        from myapp.security import PasswordStrength
        from wtforms import Form, StringField

        class F(Form):
            password = StringField(validators=[PasswordStrength()])
        # 弱密码校验失败（ValidationError 被 Form 收集进 errors）
        f = F(password='abc')
        self.assertFalse(f.validate())
        self.assertTrue(any('密码' in msg for msgs in f.errors.values() for msg in msgs))
        # 强密码通过
        f2 = F(password='abcd1234')
        self.assertTrue(f2.validate())


class TestLoginLockout(unittest.TestCase):
    """连续失败 5 次锁定 30 分钟；锁定期内拒绝；冷却期满恢复。消费 fail_login_count。"""

    def _mk_cache(self):
        store = {}

        class FakeCache:
            def get(self, k):
                return store.get(k)
            def set(self, k, v, timeout=None):
                store[k] = v
            def delete(self, k):
                store.pop(k, None)
        return FakeCache(), store

    def test_lock_after_threshold_and_unlock(self):
        from myapp.security import maybe_lock_after_fail, is_login_locked, unlock_login, LOGIN_LOCK_THRESHOLD
        fcache, store = self._mk_cache()
        user = mock.Mock()
        user.fail_login_count = LOGIN_LOCK_THRESHOLD  # 已达阈值
        with mock.patch('myapp.cache', fcache):
            remaining = maybe_lock_after_fail('bob', user)
            self.assertIsNotNone(remaining)               # 触发锁定
            self.assertGreater(remaining, 0)
            self.assertGreater(is_login_locked('bob'), 0)  # 锁定期内
            unlock_login('bob')
            self.assertEqual(is_login_locked('bob'), 0)    # 解锁恢复

    def test_below_threshold_no_lock(self):
        from myapp.security import maybe_lock_after_fail, is_login_locked
        fcache, _ = self._mk_cache()
        user = mock.Mock()
        user.fail_login_count = 3
        with mock.patch('myapp.cache', fcache):
            self.assertIsNone(maybe_lock_after_fail('ann', user))
            self.assertEqual(is_login_locked('ann'), 0)

    def test_expired_lock_auto_unlocks(self):
        # 锁期已过：视为未锁定并清除
        from myapp.security import is_login_locked, unlock_login
        fcache, store = self._mk_cache()
        import time
        store['login_lock:carl'] = int(time.time()) - 100  # 过期
        with mock.patch('myapp.cache', fcache):
            self.assertEqual(is_login_locked('carl'), 0)
            self.assertNotIn('login_lock:carl', store)

    def test_lock_locked_user_blocked_in_login(self):
        # 锁定期间登录被拒（login 出现锁定文案且带剩余时间），通过 project 的检查函数族验证
        from myapp.security import is_login_locked
        fcache, store = self._mk_cache()
        import time
        store['login_lock:dave'] = int(time.time()) + 300  # 锁到 5 分钟后
        with mock.patch('myapp.cache', fcache):
            self.assertAlmostEqual(is_login_locked('dave'), 300, delta=5)


class TestPasswordExposure(unittest.TestCase):
    """移除登录明文 print 与用户详情/API 的 password 列暴露。"""

    def test_show_columns_no_password(self):
        from myapp.security import MyUserRemoteUserModelView_Base
        self.assertNotIn('password', MyUserRemoteUserModelView_Base.show_columns)
        self.assertNotIn('password', MyUserRemoteUserModelView_Base.list_columns)

    def test_password_not_in_print(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'project.py')
        with open(path) as f:
            src = f.read()
        self.assertNotIn('print("The message was: ", password)', src)
        self.assertNotIn('print(\'The message was: \', password)', src)

    def test_auto_register_hashes_password(self):
        # 自动注册不再明文入库：add_org_user 落库的是哈希（真实 sm + 唯一用户名，结束后清理）
        from myapp import app, db, security_manager
        from myapp.security import MyUser
        from werkzeug.security import check_password_hash
        import uuid
        uname = 'pwhash_' + uuid.uuid4().hex[:8]
        try:
            with app.app_context():
                security_manager.add_org_user(uname, uname, '', '', '%s@test.com' % uname, [], password='Abcd1234')
                fetched = db.session.query(MyUser).filter_by(username=uname).first()
                self.assertIsNotNone(fetched)
                self.assertTrue(fetched.password.startswith('pbkdf2'))       # 哈希存储，非明文
                self.assertTrue(check_password_hash(fetched.password, 'Abcd1234'))
        finally:
            with app.app_context():
                u = db.session.query(MyUser).filter_by(username=uname).first()
                if u:
                    db.session.delete(u)
                    db.session.commit()


if __name__ == '__main__':
    unittest.main()