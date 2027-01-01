"""迁移 b2c3d4e5f6a7：算力租赁 rental_instance / 存储租赁 storage_lease。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'b2c3d4e5f6a7_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_b2c3d4e5f6a7', MIGRATION_PATH)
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


class RentalMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def test_revision_chain(self):
        migration = load_migration()
        self.assertEqual(migration.revision, 'b2c3d4e5f6a7')
        # 2027-01-01 集成：迁移链重排为单链（b1c2d3e4f5a6→b2c3→c1d2→d1e2→e1f2→f3e2）
        self.assertEqual(migration.down_revision, 'b1c2d3e4f5a6')

    def test_creates_tables_on_fresh_database(self):
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertIn('rental_instance', tables)
        self.assertIn('storage_lease', tables)
        for name in ('id', 'rental_type', 'charge_mode', 'price_per_hour', 'price_text', 'auto_renew',
                     'image_category', 'image_config', 'resource_cpu', 'resource_memory', 'resource_gpu',
                     'status', 'pod_name', 'namespace', 'host', 'url', 'ssh_host', 'ssh_port', 'ssh_user',
                     'ssh_password', 'storage_lease_id', 'start_time', 'stop_time', 'release_time', 'expand',
                     'created_on', 'changed_on', 'created_by_fk', 'changed_by_fk'):
            self.assertIn(name, self.columns('rental_instance'))
        for name in ('id', 'name', 'user_id', 'cluster', 'is_workspace', 'size', 'mount_path',
                     'pvc_name', 'status', 'expand', 'created_on', 'changed_on',
                     'created_by_fk', 'changed_by_fk'):
            self.assertIn(name, self.columns('storage_lease'))

    def test_idempotent_when_tables_exist(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertIn('rental_instance', tables)
        self.assertIn('storage_lease', tables)

    def test_downgrade_drops_tables(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertNotIn('rental_instance', tables)
        self.assertNotIn('storage_lease', tables)


if __name__ == '__main__':
    unittest.main()
