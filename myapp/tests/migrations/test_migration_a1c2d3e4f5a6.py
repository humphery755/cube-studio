import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'a1c2d3e4f5a6_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_a1c2d3e4f5a6', MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_direction(engine, direction):
    migration = load_migration()
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            getattr(migration, direction)()
        if conn.in_transaction():
            conn.commit()


def answer_type(engine):
    columns = {c['name']: c for c in sa.inspect(engine).get_columns('chat_log')}
    return str(columns['answer']['type']).upper()


class ChatLogAnswerMigrationTest(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                'CREATE TABLE chat_log (id INTEGER PRIMARY KEY, answer VARCHAR(5000))')

    def test_upgrade_changes_answer_to_text(self):
        run_direction(self.engine, 'upgrade')
        self.assertTrue(answer_type(self.engine).startswith('TEXT'))

    def test_downgrade_restores_varchar(self):
        run_direction(self.engine, 'upgrade')
        run_direction(self.engine, 'downgrade')
        self.assertEqual(answer_type(self.engine), 'VARCHAR(5000)')


if __name__ == '__main__':
    unittest.main()
