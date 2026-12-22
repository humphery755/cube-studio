import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 views 域测试同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import _db_uri_for_display


class TestDbUriForDisplay(unittest.TestCase):
    def test_masks_password_keeps_host_user_db(self):
        uri = "mysql+pymysql://root:secret@192.168.0.1:3306/cube-studio?charset=utf8mb4"
        out = _db_uri_for_display(uri)
        self.assertNotIn("secret", out)
        self.assertIn("root:***@192.168.0.1:3306/cube-studio", out)
        self.assertIn("charset=utf8mb4", out)

    def test_empty_uri_returns_empty(self):
        self.assertEqual(_db_uri_for_display(""), "")

    def test_unparseable_uri_never_returns_raw(self):
        # 非法串里可能带口令形态的文本，解析失败时宁可无输出也不能回显原文
        raw = "not-a-uri-with-pass=xxx"
        self.assertNotIn("xxx", _db_uri_for_display(raw))

    def test_current_conf_uri_display_is_sanitized(self):
        # 当前生效配置（.env.local 推导）脱敏后口令必须被打码
        from myapp import conf
        uri = conf.get('SQLALCHEMY_DATABASE_URI', '')
        if not uri:
            self.skipTest("当前环境无 SQLALCHEMY_DATABASE_URI")
        out = _db_uri_for_display(uri)
        self.assertIn(":***@", out)


if __name__ == '__main__':
    unittest.main()
