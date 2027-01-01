"""迁移 c1d2e3f4a5b6：标注平台平台侧管理表 label_project / label_assignment / label_review / label_quality。"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'c1d2e3f4a5b6_.py')

TABLES = ('label_project', 'label_assignment', 'label_review', 'label_quality')


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_c1d2e3f4a5b6', MIGRATION_PATH)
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


class LabelStudioMigrationTest(unittest.TestCase):

    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def columns(self, table):
        return {c['name'] for c in sa.inspect(self.engine).get_columns(table)}

    def test_revision_chain(self):
        migration = load_migration()
        self.assertEqual(migration.revision, 'c1d2e3f4a5b6')
        # 2027-01-01 集成：迁移链重排为单链（b1c2d3e4f5a6→b2c3→c1d2→d1e2→e1f2→f3e2）
        self.assertEqual(migration.down_revision, 'b2c3d4e5f6a7')

    def test_creates_all_tables(self):
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        for table in TABLES:
            self.assertIn(table, tables)
        for name in ('id', 'ls_project_id', 'project_id', 'title', 'status', 'task_number',
                     'finished_task_number', 'last_synced_on', 'expand',
                     'created_by_fk', 'changed_by_fk', 'created_on', 'changed_on'):
            self.assertIn(name, self.columns('label_project'))
        for name in ('id', 'ls_project_id', 'ls_task_id', 'assignee_id', 'status', 'due_date', 'expand',
                     'created_by_fk', 'changed_by_fk', 'created_on', 'changed_on'):
            self.assertIn(name, self.columns('label_assignment'))
        for name in ('id', 'ls_project_id', 'ls_task_id', 'ls_annotation_id', 'assignee_id', 'reviewer_id',
                     'decision', 'score', 'comment', 'expand',
                     'created_by_fk', 'changed_by_fk', 'created_on', 'changed_on'):
            self.assertIn(name, self.columns('label_review'))
        for name in ('id', 'ls_project_id', 'user_id', 'submitted_count', 'approved_count',
                     'rejected_count', 'avg_score', 'last_calculated_on', 'expand',
                     'created_by_fk', 'changed_by_fk', 'created_on', 'changed_on'):
            self.assertIn(name, self.columns('label_quality'))

    def test_idempotent_when_tables_exist(self):
        run_migration('upgrade', self.engine)
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        for table in TABLES:
            self.assertIn(table, tables)

    def test_upgrade_after_partial_tables_only_creates_missing(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        with self.engine.begin() as conn:
            conn.execute(sa.text(
                'CREATE TABLE label_quality (id INTEGER PRIMARY KEY, ls_project_id INTEGER, user_id INTEGER)'))
        run_migration('upgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        for table in TABLES:
            self.assertIn(table, tables)

    def test_downgrade_drops_tables(self):
        run_migration('upgrade', self.engine)
        run_migration('downgrade', self.engine)
        tables = sa.inspect(self.engine).get_table_names()
        for table in TABLES:
            self.assertNotIn(table, tables)


if __name__ == '__main__':
    unittest.main()
