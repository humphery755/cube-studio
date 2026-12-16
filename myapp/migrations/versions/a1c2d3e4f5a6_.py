"""chat_log.answer 改为 Text（问答全文落库）

Revision ID: a1c2d3e4f5a6
Revises: b7c4e1a9d2f3
Create Date: 2026-12-16

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a1c2d3e4f5a6'
down_revision = 'b7c4e1a9d2f3'
branch_labels = None
depends_on = None


def upgrade():
    # 问答全文落库：原 String(5000) 装不下长回答。batch 模式兼容 sqlite，MySQL 直接 ALTER。
    with op.batch_alter_table('chat_log') as batch_op:
        batch_op.alter_column('answer', existing_type=sa.String(length=5000),
                              type_=sa.Text(), existing_nullable=False)


def downgrade():
    with op.batch_alter_table('chat_log') as batch_op:
        batch_op.alter_column('answer', existing_type=sa.Text(),
                              type_=sa.String(length=5000), existing_nullable=False)
