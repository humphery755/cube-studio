"""M9 chat 知识库开关迁移单测：在 sqlite 上预建 chat 表后跑 upgrade，断言 6 布尔列新增且默认关闭。

与仓库既有迁移测试同型（b7c4e1a9d2f3 模式）：直接加载迁移模块用 alembic Operations 在内存 sqlite 上执行。
"""
import importlib.util
import os
import unittest

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATION_PATH = os.path.join(HERE, '..', '..', 'migrations', 'versions', 'a9b8c7d6e5f4_.py')

SWITCH_COLUMNS = [
    'enabled_upload_file',
    'enabled_safety_detection',
    'enabled_ocr',
    'enabled_search',
    'enabled_thinking',
    'enable_asr',
]


def load_migration():
    spec = importlib.util.spec_from_file_location('migration_a9b8c7d6e5f4', MIGRATION_PATH)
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


class ChatSwitchMigrationTest(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)

    def _create_chat_table(self):
        # 模拟迁移前 chat 表（只含 id 列即可，add_column 只关心表存在）
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                'CREATE TABLE chat (id INTEGER PRIMARY KEY, name VARCHAR(200), service_config TEXT)')
            conn.exec_driver_sql("INSERT INTO chat (id, name) VALUES (1, 'demo')")

    def columns(self):
        return {c['name'] for c in sa.inspect(self.engine).get_columns('chat')}

    def test_adds_six_boolean_columns_default_false(self):
        self._create_chat_table()
        run_upgrade(self.engine)
        cols = self.columns()
        for name in SWITCH_COLUMNS:
            self.assertIn(name, cols)
        with self.engine.connect() as conn:
            row = conn.exec_driver_sql('SELECT enabled_upload_file, enable_asr FROM chat WHERE id=1').fetchone()
        self.assertEqual(row[0], 0)
        self.assertEqual(row[1], 0)

    def test_idempotent_on_existing_column(self):
        self._create_chat_table()
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                'ALTER TABLE chat ADD COLUMN enabled_upload_file BOOLEAN NOT NULL DEFAULT 0')
        run_upgrade(self.engine)
        cols = self.columns()
        self.assertIn('enabled_upload_file', cols)
        self.assertIn('enabled_search', cols)  # 其余列正常补上

    def test_noop_when_chat_table_missing(self):
        # 表不存在时空跑不抛错（幂等迁移链）
        run_upgrade(self.engine)
        self.assertNotIn('chat', sa.inspect(self.engine).get_table_names())


if __name__ == '__main__':
    unittest.main()