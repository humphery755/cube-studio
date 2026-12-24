import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'b7c4e1a9d2f3_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_b7c4e1a9d2f3', MIGRATION_PATH)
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


class ServicePipelineConfigMigrationTest(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self):
        return {c['name'] for c in sa.inspect(self.engine).get_columns('service_pipeline')}

    def test_creates_table_on_fresh_database(self):
        run_upgrade(self.engine)
        self.assertIn('service_pipeline', sa.inspect(self.engine).get_table_names())
        for name in ('id', 'name', 'describe', 'project_id', 'dag_json', 'images', 'image_pull_policy',
                     'parallelism', 'config', 'created_on', 'changed_on', 'created_by_fk', 'changed_by_fk'):
            self.assertIn(name, self.columns())

    def test_adds_column_when_table_exists(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql('CREATE TABLE service_pipeline (id INTEGER PRIMARY KEY, name VARCHAR(100))')
            conn.exec_driver_sql("INSERT INTO service_pipeline (id, name) VALUES (1, 'a')")
        run_upgrade(self.engine)
        self.assertIn('config', self.columns())
        with self.engine.connect() as conn:
            rows = conn.exec_driver_sql('SELECT config FROM service_pipeline').fetchall()
        self.assertEqual(rows, [('{}',)])

    def test_backfills_existing_null_config(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql('CREATE TABLE service_pipeline (id INTEGER PRIMARY KEY, config TEXT)')
            conn.exec_driver_sql('INSERT INTO service_pipeline (id, config) VALUES (1, NULL)')
        run_upgrade(self.engine)
        with self.engine.connect() as conn:
            rows = conn.exec_driver_sql('SELECT config FROM service_pipeline').fetchall()
        self.assertEqual(rows, [('{}',)])


if __name__ == '__main__':
    unittest.main()
