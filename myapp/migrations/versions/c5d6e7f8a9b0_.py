"""add notebook resource_rdma column (G2-4)

Revision ID: c5d6e7f8a9b0
Revises: a2b3c4d5e6f7
Create Date: 2026-12-27

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'c5d6e7f8a9b0'
down_revision = 'a2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade():
    # task 表已有 354ff240b2e7 的 resource_rdma；notebook 表补同列（G2-4 RDMA 下发）
    inspector = sa.inspect(op.get_bind())
    if 'notebook' in inspector.get_table_names():
        existing = {c['name'] for c in inspector.get_columns('notebook')}
        if 'resource_rdma' not in existing:
            op.add_column(
                'notebook',
                sa.Column('resource_rdma', sa.String(length=100), nullable=True, comment='rdma的资源数量'),
            )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'notebook' in inspector.get_table_names():
        existing = {c['name'] for c in inspector.get_columns('notebook')}
        if 'resource_rdma' in existing:
            op.drop_column('notebook', 'resource_rdma')