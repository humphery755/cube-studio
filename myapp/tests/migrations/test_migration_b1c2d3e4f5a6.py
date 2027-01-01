"""迁移 b1c2d3e4f5a6：invoice 表 + quota 历史总和列（幂等）。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'b1c2d3e4f5a6_.py')

INVOICE_COLUMNS = ('id', 'apply_date', 'content', 'header', 'amount', 'method', 'property',
                   'status', 'rejection', 'expand', 'created_on', 'changed_on',
                   'created_by_fk', 'changed_by_fk')
HISTORY_COLUMNS = ('max_history_cpu', 'max_history_mem', 'max_history_gpu')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_b1c2d3e4f5a6', MIGRATION_PATH)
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


class BillingInvoiceMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def _create_quota_table(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                'CREATE TABLE quota (id INTEGER PRIMARY KEY, name VARCHAR(200), max_parallel_cpu INTEGER)')
            conn.exec_driver_sql("INSERT INTO quota (id, name, max_parallel_cpu) VALUES (1, 'q', 8)")

    def test_creates_invoice_table(self):
        run_migration('upgrade', self.engine)
        self.assertIn('invoice', sa.inspect(self.engine).get_table_names())
        cols = self.columns('invoice')
        for name in INVOICE_COLUMNS:
            self.assertIn(name, cols)

    def test_adds_quota_history_columns_with_zero_default(self):
        self._create_quota_table()
        run_migration('upgrade', self.engine)
        cols = self.columns('quota')
        for name in HISTORY_COLUMNS:
            self.assertIn(name, cols)
        with self.engine.connect() as conn:
            row = conn.exec_driver_sql(
                'SELECT max_history_cpu, max_history_gpu FROM quota WHERE id=1').fetchone()
        self.assertEqual(tuple(row), (0, 0))

    def test_idempotent(self):
        self._create_quota_table()
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        self.assertIn('invoice', sa.inspect(self.engine).get_table_names())
        for name in HISTORY_COLUMNS:
            self.assertIn(name, self.columns('quota'))

    def test_noop_without_quota_table(self):
        # 表不存在时空跑不抛错（幂等迁移链）；invoice 仍创建
        run_migration('upgrade', self.engine)
        self.assertIn('invoice', sa.inspect(self.engine).get_table_names())
        self.assertNotIn('quota', sa.inspect(self.engine).get_table_names())

    def test_downgrade_drops_invoice_and_history_columns(self):
        self._create_quota_table()
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        self.assertNotIn('invoice', sa.inspect(self.engine).get_table_names())
        cols = self.columns('quota')
        self.assertIn('max_parallel_cpu', cols)
        for name in HISTORY_COLUMNS:
            self.assertNotIn(name, cols)


if __name__ == '__main__':
    unittest.main()
