import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'c3d4e5f6a7b8_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_c3d4e5f6a7b8', MIGRATION_PATH)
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


class PipelinePriorityBackfillTest(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def _create_pipeline_table(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                'CREATE TABLE pipeline (id INTEGER PRIMARY KEY, priority VARCHAR(100))')

    def test_backfills_null_priority_to_high(self):
        self._create_pipeline_table()
        with self.engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO pipeline (id, priority) VALUES (1, NULL), (2, 'low')")
        run_upgrade(self.engine)
        with self.engine.connect() as conn:
            rows = conn.exec_driver_sql('SELECT priority FROM pipeline ORDER BY id').fetchall()
        self.assertEqual(rows, [('high',), ('low',)])

    def test_no_rows_no_error(self):
        self._create_pipeline_table()
        run_upgrade(self.engine)
        with self.engine.connect() as conn:
            count = conn.exec_driver_sql('SELECT COUNT(*) FROM pipeline').fetchone()[0]
        self.assertEqual(count, 0)


if __name__ == '__main__':
    unittest.main()
