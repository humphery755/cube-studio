"""D3 达梦/gauss 引擎注册与连接串模板测试（环境受限档：无真实 DM/Gauss 库，只验注册与模板）。

覆盖：
- SUPPORTED_ENGINES 注册存在性（dm→dm 方言、gauss→postgresql 方言）；
- 未注册引擎报错文案里带出已注册引擎；
- 前端引擎选项 db_uri_demo 与引擎实现 engine_impls 同步注册（含官方 URI 模板）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.utils.sqllab.query_exec import SUPPORTED_ENGINES, execute_query
from myapp.views.view_sqllab import db_uri_demo, engine_impls


class SqllabDmGaussEngineTest(unittest.TestCase):
    def test_dm_engine_registered(self):
        # dm 走 dm+dmPython 方言，驱动装上后 create_engine 方言名应匹配 dm
        self.assertIn('dm', SUPPORTED_ENGINES)
        self.assertEqual(SUPPORTED_ENGINES['dm'], 'dm')

    def test_gauss_reuses_postgres_dialect(self):
        # gauss 复用 postgresql 方言（官方口径）
        self.assertIn('gauss', SUPPORTED_ENGINES)
        self.assertEqual(SUPPORTED_ENGINES['gauss'], 'postgresql')

    def test_unknown_engine_error_lists_registered_engines(self):
        with self.assertRaises(RuntimeError) as ctx:
            execute_query('does_not_exist', 'mysql+pymysql://u:p@h/d', 'SELECT 1')
        self.assertIn('引擎未实现', str(ctx.exception))
        self.assertIn('dm', str(ctx.exception))
        self.assertIn('gauss', str(ctx.exception))

    def test_dm_uri_template(self):
        # 官方协议 dm+dmPython://$username:$password@$host:5236/$schema
        self.assertIn('dm', db_uri_demo)
        self.assertEqual(db_uri_demo['dm'], ['dm+dmPython://$username:$password@$host:5236/$schema'])

    def test_gauss_uri_template_uses_pg_dialect(self):
        # gauss 复用 postgresql 方言，连接串仍是 postgresql+psycopg2
        self.assertIn('gauss', db_uri_demo)
        self.assertEqual(db_uri_demo['gauss'], ['postgresql+psycopg2://$username:$password@$host:5432/$database'])

    def test_engine_impls_registered(self):
        # 查询执行实现表同步注册，避免注册了方言却无 executor
        self.assertIn('dm', engine_impls)
        self.assertIn('gauss', engine_impls)


if __name__ == '__main__':
    unittest.main()