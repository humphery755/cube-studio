import importlib.util
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, '..', '..', 'create_db.py')


class FakeCursor:
    def __init__(self):
        self.sqls = []

    def execute(self, sql):
        self.sqls.append(sql)

    def commit(self):
        pass

    def close(self):
        pass


class FakeConnection:
    def __init__(self):
        self.cursor_obj = FakeCursor()

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        pass

    def close(self):
        pass


def run_create_db(dsn):
    """用假的 pymysql 执行 create_db.py，返回（执行的 SQL 列表, 连接参数）。"""
    conn = FakeConnection()
    connect_kwargs = {}

    def connect(**kwargs):
        connect_kwargs.update(kwargs)
        return conn

    fake_pymysql = types.ModuleType('pymysql')
    fake_pymysql.connect = connect
    saved_pymysql = sys.modules.get('pymysql')
    saved_dsn = os.environ.get('MYSQL_SERVICE')
    sys.modules['pymysql'] = fake_pymysql
    os.environ['MYSQL_SERVICE'] = dsn
    try:
        spec = importlib.util.spec_from_file_location('create_db_under_test', MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        if saved_dsn is None:
            os.environ.pop('MYSQL_SERVICE', None)
        else:
            os.environ['MYSQL_SERVICE'] = saved_dsn
        if saved_pymysql is None:
            sys.modules.pop('pymysql', None)
        else:
            sys.modules['pymysql'] = saved_pymysql
    return conn.cursor_obj.sqls, connect_kwargs


class CreateDbTest(unittest.TestCase):
    def test_quotes_database_name_with_hyphen(self):
        sqls, _ = run_create_db('mysql+pymysql://u:p@127.0.0.1:3306/cube-studio')
        self.assertEqual(len(sqls), 1)
        self.assertIn('CREATE DATABASE IF NOT EXISTS `cube-studio`', sqls[0])

    def test_escapes_backtick_in_database_name(self):
        sqls, _ = run_create_db('mysql+pymysql://u:p@127.0.0.1:3306/cube`x')
        self.assertIn('`cube``x`', sqls[0])

    def test_connects_without_database(self):
        _, kwargs = run_create_db('mysql+pymysql://u:p@127.0.0.1:3306/cube-studio')
        self.assertEqual(kwargs['host'], '127.0.0.1')
        self.assertEqual(kwargs['port'], 3306)
        self.assertEqual(kwargs['user'], 'u')
        self.assertEqual(kwargs['password'], 'p')

    def test_rejects_missing_database_name(self):
        with self.assertRaises(ValueError):
            run_create_db('mysql+pymysql://u:p@127.0.0.1:3306/')


if __name__ == '__main__':
    unittest.main()
