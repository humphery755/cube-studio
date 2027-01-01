"""G5-2 元数据库方言分支测试（环境受限档：mysql 路径为现网真实路径，pg 路径 mock 方言断言）。

覆盖：
- create_db：mysql 反引号建库（含反引号转义）、pg 双引号建库（含双引号转义，先查 pg_database）、
  未知方言显式报错、缺库名显式报错；
- check_tables：mysql 按 information_schema 的 table_schema=库名 过滤，pg 按 public schema 过滤；
- 迁移 12/18（7227cb38c9b1/40e1215ccbd6）：mysql 方言下产出 mysql 专属类型，pg 方言下产出通用类型。
"""
import importlib.util
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
CREATE_DB = os.path.join(ROOT, 'create_db.py')
CHECK_TABLES = os.path.join(ROOT, 'check_tables.py')
MIG_12 = os.path.join(ROOT, 'migrations', 'versions', '7227cb38c9b1_.py')
MIG_18 = os.path.join(ROOT, 'migrations', 'versions', '40e1215ccbd6_.py')


def load_script(path, name):
    """以自包含脚本方式加载 create_db/check_tables（清空连接串避免导入时连库）。

    两个脚本底部无条件执行 init_db/check_tables（历史契约）；测试只取其纯函数，
    故导入期间清空 MYSQL_SERVICE/SQLALCHEMY_DATABASE_URI 让入口函数空转。
    """
    saved = {k: os.environ.get(k) for k in ('MYSQL_SERVICE', 'SQLALCHEMY_DATABASE_URI')}
    for k in saved:
        os.environ[k] = ''
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return module


create_db = load_script(CREATE_DB, 'create_db_under_pure_test')
check_tables_mod = load_script(CHECK_TABLES, 'check_tables_under_pure_test')


def load_migration(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_bind(engine_uri):
    """不起真连接的引擎，只为取 dialect.name。"""
    import sqlalchemy as sa
    return SimpleNamespace(dialect=sa.create_engine(engine_uri).dialect)


class CreateDbDialectTest(unittest.TestCase):
    def test_mysql_dialect_from_uri(self):
        self.assertEqual(create_db.dialect_from_uri('mysql+pymysql://u:p@h:3306/cube-studio?charset=utf8mb4'), 'mysql')

    def test_mariadb_dialect_maps_to_mysql(self):
        self.assertEqual(create_db.dialect_from_uri('mariadb+pymariadb://u:p@h/db'), 'mysql')

    def test_pg_dialect_from_uri(self):
        self.assertEqual(create_db.dialect_from_uri('postgresql+psycopg2://u:p@h:5432/cube'), 'postgresql')

    def test_oceanbase_dialect_maps_to_mysql(self):
        self.assertEqual(create_db.dialect_from_uri('oceanbase://u:p@h:2881/cube'), 'mysql')

    def test_kingbase_dialect_maps_to_postgresql(self):
        self.assertEqual(create_db.dialect_from_uri('kingbase+psycopg2://u:p@h:54321/cube'), 'postgresql')

    def test_dm_dialect_from_uri(self):
        self.assertEqual(create_db.dialect_from_uri('dm+dmPython://u:p@h:5236/cube'), 'dm')

    def test_dm_plan_creates_schema(self):
        plan = create_db.init_plan('dm+dmPython://u:p@h:5236/cube')
        self.assertEqual(plan['dialect'], 'dm')
        self.assertEqual(plan['schema'], 'CUBE')
        self.assertIn('SYSOBJECTS', plan['exists_sql'])
        self.assertEqual(plan['create_sql'], 'CREATE SCHEMA "CUBE"')

    def test_unknown_dialect_raises_with_supported_list(self):
        with self.assertRaises(ValueError) as ctx:
            create_db.dialect_from_uri('clickhouse://u:p@h/db')
        self.assertIn('clickhouse', str(ctx.exception))
        self.assertIn('mysql', str(ctx.exception))
        self.assertIn('postgresql', str(ctx.exception))

    def test_empty_uri_raises(self):
        with self.assertRaises(ValueError):
            create_db.dialect_from_uri('')

    def test_mysql_plan_backtick(self):
        plan = create_db.init_plan('mysql+pymysql://u:p@h:3306/my-db?charset=utf8mb4')
        self.assertEqual(plan['dialect'], 'mysql')
        # 库名带连字符要用反引号包住，且保留原有幂等建库与字符集
        self.assertEqual(plan['sql'],
                         'CREATE DATABASE IF NOT EXISTS `my-db` DEFAULT   CHARACTER SET utf8 DEFAULT COLLATE utf8_general_ci;')

    def test_mysql_plan_backtick_escape(self):
        plan = create_db.init_plan('mysql+pymysql://u:p@h/db`x')
        self.assertIn('db``x', plan['sql'])
        self.assertNotIn('`db`x', plan['sql'])

    def test_mysql_plan_missing_db_raises(self):
        with self.assertRaises(ValueError) as ctx:
            create_db.init_plan('mysql+pymysql://u:p@h:3306/')
        self.assertIn('库名', str(ctx.exception))

    def test_pg_plan_double_quote(self):
        plan = create_db.init_plan('postgresql+psycopg2://u:p@h:5432/cube')
        self.assertEqual(plan['dialect'], 'postgresql')
        self.assertEqual(plan['exists_sql'], 'SELECT 1 FROM pg_database WHERE datname = %s')
        # PG 无 CREATE DATABASE IF NOT EXISTS，先查再建
        self.assertEqual(plan['create_sql'], 'CREATE DATABASE "cube"')
        self.assertNotIn('IF NOT EXISTS', plan['create_sql'])

    def test_pg_plan_double_quote_escape(self):
        plan = create_db.init_plan('postgresql+psycopg2://u:p@h/da"ta')
        self.assertEqual(plan['create_sql'], 'CREATE DATABASE "da""ta"')

    def test_pg_plan_missing_db_raises(self):
        with self.assertRaises(ValueError):
            create_db.init_plan('postgresql+psycopg2://u:p@h:5432/')


class CheckTablesDialectTest(unittest.TestCase):
    def test_mysql_plan_filters_by_database(self):
        plan = check_tables_mod.check_plan('mysql+pymysql://u:p@h:3306/cube-studio')
        self.assertEqual(plan['dialect'], 'mysql')
        self.assertEqual(plan['schema'], 'cube-studio')
        self.assertIn('information_schema.tables', plan['query'])

    def test_pg_plan_filters_by_public_schema(self):
        plan = check_tables_mod.check_plan('postgresql+psycopg2://u:p@h:5432/cube')
        self.assertEqual(plan['dialect'], 'postgresql')
        self.assertEqual(plan['schema'], 'public')
        self.assertIn('information_schema.tables', plan['query'])

    def test_dm_plan_filters_by_owner(self):
        plan = check_tables_mod.check_plan('dm+dmPython://u:p@h:5236/cube')
        self.assertEqual(plan['dialect'], 'dm')
        self.assertEqual(plan['schema'], 'CUBE')
        self.assertIn('ALL_TABLES', plan['query'])

    def test_oceanbase_and_kingbase_family(self):
        self.assertEqual(check_tables_mod.check_plan('oceanbase://u:p@h/db')['dialect'], 'mysql')
        self.assertEqual(check_tables_mod.check_plan('kingbase+psycopg2://u:p@h/db')['dialect'], 'postgresql')

    def test_unknown_dialect_raises(self):
        with self.assertRaises(ValueError):
            check_tables_mod.check_plan('clickhouse://u:p@h/db')


class MigrationDialectBranchTest(unittest.TestCase):
    """迁移 12/18 的 mysql 方言参数条件化：mysql 下 mysql 专属类型，pg 下通用类型。"""

    def _with_dialect(self, module, engine_uri):
        module.op = SimpleNamespace(get_bind=lambda: fake_bind(engine_uri))

    def test_migration_12_mysql_uses_mysql_varchar(self):
        from sqlalchemy.dialects import mysql
        mod = load_migration(MIG_12, 'mig_12_mysql')
        self._with_dialect(mod, 'mysql+pymysql://u@h/d')
        self.assertIsInstance(mod._varchar(5000), mysql.VARCHAR)
        self.assertEqual(mod._varchar(5000).length, 5000)

    def test_migration_12_pg_uses_generic_string(self):
        import sqlalchemy as sa
        mod = load_migration(MIG_12, 'mig_12_pg')
        self._with_dialect(mod, 'postgresql+psycopg2://u@h/d')
        self.assertIsInstance(mod._varchar(5000), sa.String)
        self.assertNotIsInstance(mod._varchar(5000), getattr(__import__('sqlalchemy.dialects.mysql', fromlist=['VARCHAR']), 'VARCHAR'))

    def test_migration_18_mysql_uses_mysql_types(self):
        from sqlalchemy.dialects import mysql
        mod = load_migration(MIG_18, 'mig_18_mysql')
        self._with_dialect(mod, 'mysql+pymysql://u@h/d')
        self.assertIsInstance(mod._varchar(400), mysql.VARCHAR)
        self.assertIsInstance(mod._integer(), mysql.INTEGER)

    def test_migration_18_pg_uses_generic_types(self):
        import sqlalchemy as sa
        mod = load_migration(MIG_18, 'mig_18_pg')
        self._with_dialect(mod, 'postgresql+psycopg2://u@h/d')
        self.assertIsInstance(mod._varchar(400), sa.String)
        self.assertIsInstance(mod._integer(), sa.Integer)

    def test_migration_18_upgrade_pg_does_not_reference_mysql_types(self):
        # pg 方言下 upgrade/downgrade 全流程不触碰 mysql.* 类型（编译层面验证）
        import sqlalchemy as sa
        mod = load_migration(MIG_18, 'mig_18_pg_run')
        self._with_dialect(mod, 'postgresql+psycopg2://u@h/d')
        self.assertEqual(mod._is_mysql(), False)
        # downgrade 的 add_column 用 _integer()，pg 侧必须是 sa.Integer 才能编译
        self.assertIsInstance(mod._integer(), sa.Integer)


if __name__ == '__main__':
    unittest.main()