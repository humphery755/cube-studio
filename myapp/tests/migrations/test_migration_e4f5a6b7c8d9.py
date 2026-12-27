import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'e4f5a6b7c8d9_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_e4f5a6b7c8d9', MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_upgrade(engine):
    migration = load_migration()
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            migration.upgrade()
        if conn.in_transaction():
            conn.commit()


def columns(engine):
    return {c['name'] for c in sa.inspect(engine).get_columns('approval')}


class ApprovalMigrationTest(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def test_creates_table_on_fresh_database(self):
        run_upgrade(self.engine)
        self.assertIn('approval', sa.inspect(self.engine).get_table_names())
        for name in ('id', 'name', 'type', 'related_object', 'apply_json', 'stages',
                     'current_stage', 'status', 'expand',
                     'created_on', 'changed_on', 'created_by_fk', 'changed_by_fk'):
            self.assertIn(name, columns(self.engine))

    def test_idempotent_when_table_exists(self):
        # guard 幂等：表已存在（dev 直建）时不重复创建
        with self.engine.begin() as conn:
            conn.exec_driver_sql('CREATE TABLE approval (id INTEGER PRIMARY KEY, name VARCHAR(100))')
        run_upgrade(self.engine)
        self.assertIn('approval', sa.inspect(self.engine).get_table_names())


if __name__ == '__main__':
    unittest.main()