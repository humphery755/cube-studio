import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, 'migrations', 'versions', 'd4e5f6a7b8c9_.py')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_d4e5f6a7b8c9', MIGRATION_PATH)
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


def rows(engine, table, order='id'):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sa.text(
            'SELECT id, name, version FROM %s ORDER BY %s' % (table, order)))]


class DuplicateUniqueMigrationTest(unittest.TestCase):
    """验证 d4e5f6a7b8c9：清理存量重复 + 加唯一约束，重复插入被拒，downgrade 可回退"""

    def _make_engine(self):
        engine = sa.create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        with engine.begin() as conn:
            conn.exec_driver_sql(
                'CREATE TABLE dataset (id INTEGER PRIMARY KEY, name VARCHAR(200), version VARCHAR(200))')
            conn.exec_driver_sql(
                'CREATE TABLE model (id INTEGER PRIMARY KEY, name VARCHAR(200), version VARCHAR(200))')
        return engine

    def test_upgrade_dedupes_and_enforces_uniqueness(self):
        engine = self._make_engine()
        with engine.begin() as conn:
            conn.execute(sa.text("INSERT INTO dataset (name, version) VALUES ('dup','v1'),('dup','v1'),('only','v1'),(NULL,'v1')"))
        run_direction(engine, 'upgrade')
        # 同名同版本只保留 id 最大一条；NULL name/version 不受影响
        self.assertEqual(rows(engine, 'dataset'), [(2, 'dup', 'v1'), (3, 'only', 'v1'), (4, None, 'v1')])
        with engine.connect() as conn:
            idx = {i['name'] for i in sa.inspect(engine).get_unique_constraints('dataset')}
            self.assertIn('uniq_dataset_name_version', idx)
            idx_m = {i['name'] for i in sa.inspect(engine).get_unique_constraints('model')}
            self.assertIn('uniq_model_name_version', idx_m)
        # 唯一约束生效：插入重复被拒
        with engine.begin() as conn:
            with self.assertRaises(sa.exc.IntegrityError):
                conn.execute(sa.text("INSERT INTO dataset (name, version) VALUES ('dup','v1')"))

    def test_downgrade_drops_unique(self):
        engine = self._make_engine()
        run_direction(engine, 'upgrade')
        run_direction(engine, 'downgrade')
        with engine.connect() as conn:
            self.assertEqual(sa.inspect(engine).get_unique_constraints('dataset'), [])
            self.assertEqual(sa.inspect(engine).get_unique_constraints('model'), [])


if __name__ == '__main__':
    unittest.main()