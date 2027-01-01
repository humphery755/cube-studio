"""迁移 f3e2d1c0b9a8：chat_plugin 表（WP-J3 Agent 配置，幂等）。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'f3e2d1c0b9a8_.py')

PLUGIN_COLUMNS = ('id', 'name', 'describe', 'chat_id', 'system_prompt', 'tools', 'enabled', 'expand',
                  'created_on', 'changed_on', 'created_by_fk', 'changed_by_fk')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_f3e2d1c0b9a8', MIGRATION_PATH)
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


class ChatPluginMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def test_creates_chat_plugin_table(self):
        run_migration('upgrade', self.engine)
        self.assertIn('chat_plugin', sa.inspect(self.engine).get_table_names())
        cols = {c['name'] for c in sa.inspect(self.engine).get_columns('chat_plugin')}
        for name in PLUGIN_COLUMNS:
            self.assertIn(name, cols)

    def test_idempotent(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        self.assertIn('chat_plugin', sa.inspect(self.engine).get_table_names())

    def test_downgrade_drops_table(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('chat_plugin', sa.inspect(self.engine).get_table_names())
        run_migration('downgrade', self.engine)


if __name__ == '__main__':
    unittest.main()
