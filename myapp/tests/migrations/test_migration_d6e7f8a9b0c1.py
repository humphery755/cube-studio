"""R3 迁移 d6e7f8a9b0c1：task / notebook 表新增 org 列（成员可用资源组）。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'd6e7f8a9b0c1_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_d6e7f8a9b0c1', MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_migration(func_name, engine):
    migration = load_migration()
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            getattr(migration, func_name)()
        if conn.in_transaction():
            conn.commit()


class TaskNotebookOrgMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def _create_tables(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql('CREATE TABLE task (id INTEGER PRIMARY KEY, name VARCHAR(100))')
            conn.exec_driver_sql('CREATE TABLE notebook (id INTEGER PRIMARY KEY, name VARCHAR(100))')
            conn.exec_driver_sql("INSERT INTO task (id, name) VALUES (1, 'a')")
            conn.exec_driver_sql("INSERT INTO notebook (id, name) VALUES (1, 'b')")

    def test_adds_org_columns_and_backfills_empty(self):
        self._create_tables()
        run_migration('upgrade', self.engine)
        self.assertIn('org', self.columns('task'))
        self.assertIn('org', self.columns('notebook'))
        with self.engine.connect() as conn:
            self.assertEqual(conn.exec_driver_sql('SELECT org FROM task').fetchall(), [('',)])
            self.assertEqual(conn.exec_driver_sql('SELECT org FROM notebook').fetchall(), [('',)])

    def test_idempotent_when_column_exists(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql('CREATE TABLE task (id INTEGER PRIMARY KEY, org VARCHAR(200))')
        run_migration('upgrade', self.engine)
        self.assertIn('org', self.columns('task'))

    def test_skips_missing_tables(self):
        run_migration('upgrade', self.engine)
        self.assertEqual(sa.inspect(self.engine).get_table_names(), [])

    def test_downgrade_removes_columns(self):
        self._create_tables()
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('org', self.columns('task'))
        self.assertNotIn('org', self.columns('notebook'))


if __name__ == '__main__':
    unittest.main()
