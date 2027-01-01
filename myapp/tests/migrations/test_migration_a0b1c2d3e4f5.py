"""迁移 a0b1c2d3e4f5：计费基础表 pod / bill。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'a0b1c2d3e4f5_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_a0b1c2d3e4f5', MIGRATION_PATH)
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


class BillingFoundationMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def test_creates_pod_and_bill_tables(self):
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertIn('pod', tables)
        self.assertIn('bill', tables)
        for name in ('id', 'name', 'cluster', 'namespace', 'project_id', 'user_id', 'labels', 'annotations',
                     'node_selector', 'status', 'org', 'pod_type', 'host', 'resource', 'start_time',
                     'end_time', 'changed_on', 'expand'):
            self.assertIn(name, self.columns('pod'))
        for name in ('id', 'user_id', 'bill_id', 'status', 'date', 'amount', 'discount_amount',
                     'voucher', 'balance_payment', 'details', 'expand'):
            self.assertIn(name, self.columns('bill'))

    def test_idempotent_when_tables_exist(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertIn('pod', tables)
        self.assertIn('bill', tables)

    def test_downgrade_drops_tables(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        self.assertNotIn('pod', tables)
        self.assertNotIn('bill', tables)


if __name__ == '__main__':
    unittest.main()
