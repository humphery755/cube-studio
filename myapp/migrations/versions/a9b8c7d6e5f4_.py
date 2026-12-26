"""add chat 知识库扩展能力开关 6 布尔列

Revision ID: a9b8c7d6e5f4
Revises: d4e5f6a7b8c9
Create Date: 2026-12-26

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a9b8c7d6e5f4'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None

# 官方私有知识库.md 定义的 7 开关里除 enable_tts 已实现外，其余 6 项补列：
SWITCH_COLUMNS = [
    # (列名, 默认是否开启)
    ('enabled_upload_file', False),
    ('enabled_safety_detection', False),
    ('enabled_ocr', False),
    ('enabled_search', False),
    ('enabled_thinking', False),
    ('enable_asr', False),   # 官方开关名即 enable_asr（非 enabled_ 前缀）
]


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if 'chat' not in inspector.get_table_names():
        # 表不存在则空跑（迁移链前置负责建表），不动数据库
        return
    existing = {c['name'] for c in inspector.get_columns('chat')}
    for col, default in SWITCH_COLUMNS:
        if col in existing:
            continue
        op.add_column(
            'chat',
            sa.Column(col, sa.Boolean(), nullable=False, server_default=sa.text('0' if default is False else '1'),
                      comment='知识库扩展能力开关'),
        )


def downgrade():
    for col, _default in SWITCH_COLUMNS:
        try:
            op.drop_column('chat', col)
        except Exception:
            # 列不存在时忽略（幂等降级）
            pass