"""add approval table (G3-3 审批流)

Revision ID: e4f5a6b7c8d9
Revises: d8e9f0a1b2c3
Create Date: 2026-12-27

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e4f5a6b7c8d9'
down_revision = 'd8e9f0a1b2c3'
branch_labels = None
depends_on = None


def upgrade():
    # guard 幂等（先例：b7c4e1a9d2f3）；dev 库由脚本直接建表，alembic_version 不动
    inspector = sa.inspect(op.get_bind())
    if 'approval' not in inspector.get_table_names():
        op.create_table(
            'approval',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=False, server_default='', comment='申请标题'),
            sa.Column('type', sa.String(length=50), nullable=False, server_default='task_resource',
                      comment='申请类型：task_resource'),
            sa.Column('related_object', sa.String(length=200), nullable=False, server_default='',
                      comment='关联对象描述'),
            sa.Column('apply_json', sa.Text(), nullable=False, comment='申请参数 JSON'),
            sa.Column('stages', sa.Text(), nullable=False, comment='审批阶段 JSON'),
            sa.Column('current_stage', sa.Integer(), nullable=False, server_default='0', comment='当前阶段索引'),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='pending',
                      comment='状态：pending/approved/rejected/canceled/consumed'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'approval' in inspector.get_table_names():
        op.drop_table('approval')