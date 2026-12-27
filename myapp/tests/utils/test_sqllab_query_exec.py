import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

MODULE_PATH = os.path.join(HERE, '..', '..', 'utils', 'sqllab', 'query_exec.py')


def load_module():
    # 纯函数模块按文件路径装载，不引入 myapp 包
    spec = importlib.util.spec_from_file_location('query_exec', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class QueryExecTest(unittest.TestCase):
    def setUp(self):
        self.m = load_module()

    def test_rejects_unknown_engine(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.m.execute_query('oracle', 'oracle://host:1521/db', 'select 1 limit 1')
        self.assertIn('引擎未实现', str(ctx.exception))

    def test_all_declared_engines_have_loadable_dialects(self):
        # 引擎清单只增不减的前提：每个注册引擎的方言都能在当前依赖下加载。
        # gauss 复用 postgresql 方言（psycopg2 在依赖里）；dm 依赖按需安装的 dmPython+sqlalchemy-dm
        # 驱动（环境受限档），驱动未装时 create_engine 会报缺方言错误，故跳过该引擎的真加载断言。
        from sqlalchemy import create_engine
        sample = {
            'mysql': 'mysql+pymysql://u:p@h:3306/d',
            'postgres': 'postgresql+psycopg2://u:p@h:5432/d',
            'clickhouse': 'clickhouse+native://u:p@h:9000/d',
            'hive': 'hive://h:10000/default?auth=NOSASL',
            'presto': 'presto://u:p@h:8080/hive/default',
            'impala': 'impala://h:21050/db',
            'gauss': 'postgresql+psycopg2://u:p@h:5432/d',
        }
        for engine, dialect in self.m.SUPPORTED_ENGINES.items():
            if engine == 'dm':
                continue   # 环境受限档：dmPython 驱动按需安装，见 install/docker/requirements.txt 注释
            self.assertIn(engine, sample)
            self.assertEqual(create_engine(sample[engine]).dialect.name, dialect, engine)

    def test_rejects_dialect_mismatch(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.m.execute_query('clickhouse', 'sqlite://', 'select 1')
        self.assertIn('不匹配', str(ctx.exception))

    @unittest.skipUnless(os.getenv('MYSQL_URL'), '需要 .env.local 的 MYSQL_URL 才能连真实库')
    def test_executes_query_against_mysql(self):
        ensure_mysql_service()
        df = self.m.execute_query('mysql', os.environ['MYSQL_SERVICE'], "select 1 as a, 'x' as b limit 1")
        self.assertEqual(list(df.columns), ['a', 'b'])
        self.assertEqual(len(df), 1)
        self.assertEqual(int(df['a'][0]), 1)
        self.assertEqual(df['b'][0], 'x')

    def test_connection_failure_propagates(self):
        from sqlalchemy.exc import OperationalError
        with self.assertRaises(OperationalError):
            self.m.execute_query('mysql', 'mysql+pymysql://u:p@127.0.0.1:1/db', 'select 1 limit 1')


if __name__ == '__main__':
    unittest.main()
