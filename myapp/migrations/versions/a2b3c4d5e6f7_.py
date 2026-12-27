"""add storage 存储盘表

Revision ID: a2b3c4d5e6f7
Revises: a9b8c7d6e5f4
Create Date: 2026-12-27

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a2b3c4d5e6f7'
down_revision = 'a9b8c7d6e5f4'
branch_labels = None
depends_on = None


def upgrade():
    # 存储盘表缺失才建（迁移链幂等），已有列不重复建
    inspector = sa.inspect(op.get_bind())
    if 'storage' not in inspector.get_table_names():
        op.create_table(
            'storage',
            sa.Column('created_on', sa.DateTime(), nullable=True),
            sa.Column('changed_on', sa.DateTime(), nullable=True),
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('name', sa.String(length=100), nullable=False),
            sa.Column('describe', sa.String(length=500), nullable=False),
            sa.Column('type', sa.String(length=20), nullable=False),
            sa.Column('capacity', sa.String(length=100), nullable=False),
            sa.Column('server', sa.String(length=200), nullable=False),
            sa.Column('path', sa.String(length=200), nullable=False),
            sa.Column('mount_path', sa.String(length=200), nullable=False),
            sa.Column('expand', sa.Text(length=65536), nullable=True),
            sa.Column('created_by_fk', sa.Integer(), nullable=True),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name'),
        )
        # 首版无历史数据，直接让 name 唯一约束生效即可；默认值在模型层


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'storage' in inspector.get_table_names():
        op.drop_table('storage')