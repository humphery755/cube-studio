"""迁移 e1f2a3b4c5d6：自动学习 automl 表。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'e1f2a3b4c5d6_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_e1f2a3b4c5d6', MIGRATION_PATH)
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


class AutomlMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def test_revision_chain(self):
        migration = load_migration()
        self.assertEqual(migration.revision, 'e1f2a3b4c5d6')
        # 2027-01-01 集成：迁移链重排为单链（b1c2d3e4f5a6→b2c3→c1d2→d1e2→e1f2→f3e2）
        self.assertEqual(migration.down_revision, 'd1e2f3a4b5c6')

    def test_creates_automl_table(self):
        run_migration('upgrade', self.engine)
        self.assertIn('automl', sa.inspect(self.engine).get_table_names())
        for name in ('id', 'name', 'label', 'describe', 'scene', 'project_id', 'user_id',
                     'dataset_path', 'label_column', 'time_budget', 'metric', 'status',
                     'pipeline_id', 'model_path', 'metrics', 'expand',
                     'created_by_fk', 'changed_by_fk', 'created_on', 'changed_on'):
            self.assertIn(name, self.columns('automl'))

    def test_idempotent_when_table_exists(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        self.assertIn('automl', sa.inspect(self.engine).get_table_names())

    def test_downgrade_drops_table(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('automl', sa.inspect(self.engine).get_table_names())


if __name__ == '__main__':
    unittest.main()
