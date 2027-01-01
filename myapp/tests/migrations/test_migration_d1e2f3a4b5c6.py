"""迁移 d1e2f3a4b5c6：可视化模型定义表 model_define。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'd1e2f3a4b5c6_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_d1e2f3a4b5c6', MIGRATION_PATH)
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


class ModelDefineMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)
        migration = load_migration()
        self.assertEqual(migration.revision, 'd1e2f3a4b5c6')
        # 2027-01-01 集成：迁移链重排为单链（b1c2d3e4f5a6→b2c3→c1d2→d1e2→e1f2→f3e2）
        self.assertEqual(migration.down_revision, 'c1d2e3f4a5b6')

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def test_creates_model_define_table(self):
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertIn('model_define', tables)
        for name in ('id', 'name', 'describe', 'project_id', 'workflow', 'dag_json', 'config', 'expand',
                     'created_on', 'changed_on', 'created_by_fk', 'changed_by_fk'):
            self.assertIn(name, self.columns('model_define'))

    def test_idempotent_when_table_exists(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        self.assertIn('model_define', sa.inspect(self.engine).get_table_names())

    def test_downgrade_drops_table(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('model_define', sa.inspect(self.engine).get_table_names())


if __name__ == '__main__':
    unittest.main()
