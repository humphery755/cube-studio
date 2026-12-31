"""R6 迁移 e7f8a9b0c1d2：quota 配额表。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'e7f8a9b0c1d2_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_e7f8a9b0c1d2', MIGRATION_PATH)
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


class QuotaTableMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self):
        return {c['name'] for c in sa.inspect(self.engine).get_columns('quota')}

    def test_creates_quota_table(self):
        run_migration('upgrade', self.engine)
        self.assertIn('quota', sa.inspect(self.engine).get_table_names())
        for name in ('id', 'name', 'project_id', 'user_id', 'max_task_cpu', 'max_task_mem', 'max_task_gpu',
                     'max_parallel_cpu', 'max_parallel_mem', 'max_parallel_gpu', 'describe', 'expand'):
            self.assertIn(name, self.columns())

    def test_idempotent_when_table_exists(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        self.assertIn('quota', sa.inspect(self.engine).get_table_names())

    def test_downgrade_drops_table(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('quota', sa.inspect(self.engine).get_table_names())


if __name__ == '__main__':
    unittest.main()
