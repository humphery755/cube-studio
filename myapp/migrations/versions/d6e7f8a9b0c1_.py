"""add task/notebook org column (R3 member resource group)

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-12-31

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'd6e7f8a9b0c1'
down_revision = 'c5d6e7f8a9b0'
branch_labels = None
depends_on = None


def upgrade():
    # R3：任务/notebook 记录部署资源组（成员可用资源组内选择；空=沿用项目组约束）
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    for table in ('task', 'notebook'):
        if table in tables:
            existing = {c['name'] for c in inspector.get_columns(table)}
            if 'org' not in existing:
                op.add_column(
                    table,
                    sa.Column('org', sa.String(length=200), nullable=True, server_default='',
                              comment='部署的资源组（成员可用资源组内选择；空=沿用项目组约束）'),
                )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    for table in ('task', 'notebook'):
        if table in tables:
            existing = {c['name'] for c in inspector.get_columns(table)}
            if 'org' in existing:
                op.drop_column(table, 'org')
