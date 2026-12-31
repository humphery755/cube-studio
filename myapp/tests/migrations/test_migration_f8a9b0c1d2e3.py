"""R7 迁移 f8a9b0c1d2e3：department 部门表 + ab_user.department_id。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'f8a9b0c1d2e3_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_f8a9b0c1d2e3', MIGRATION_PATH)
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


class DepartmentMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def _create_ab_user(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql('CREATE TABLE ab_user (id INTEGER PRIMARY KEY, username VARCHAR(100))')
            conn.exec_driver_sql("INSERT INTO ab_user (id, username) VALUES (1, 'a')")

    def test_creates_department_table_and_ab_user_column(self):
        self._create_ab_user()
        run_migration('upgrade', self.engine)
        self.assertIn('department', sa.inspect(self.engine).get_table_names())
        for name in ('id', 'name', 'parent_id', 'describe', 'expand'):
            self.assertIn(name, self.columns('department'))
        self.assertIn('department_id', self.columns('ab_user'))

    def test_idempotent(self):
        self._create_ab_user()
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        self.assertIn('department_id', self.columns('ab_user'))

    def test_skips_missing_ab_user(self):
        run_migration('upgrade', self.engine)
        self.assertIn('department', sa.inspect(self.engine).get_table_names())

    def test_downgrade_removes_table_and_column(self):
        self._create_ab_user()
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('department', sa.inspect(self.engine).get_table_names())
        self.assertNotIn('department_id', self.columns('ab_user'))


if __name__ == '__main__':
    unittest.main()
