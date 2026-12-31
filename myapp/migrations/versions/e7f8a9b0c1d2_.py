"""add quota table (R6 quota management)

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-12-31

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e7f8a9b0c1d2'
down_revision = 'd6e7f8a9b0c1'
branch_labels = None
depends_on = None


def upgrade():
    # R6 配额管理对象：项目组/用户维度的单任务与并行任务资源上限（0=不限）
    inspector = sa.inspect(op.get_bind())
    if 'quota' not in inspector.get_table_names():
        op.create_table(
            'quota',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=False, server_default='', comment='配额名称'),
            sa.Column('project_id', sa.Integer(), nullable=True, comment='项目组 id（空=不限项目组）'),
            sa.Column('user_id', sa.Integer(), nullable=True, comment='用户 id（空=项目组级）'),
            sa.Column('max_task_cpu', sa.Integer(), nullable=False, server_default='0', comment='单任务 CPU 上限（0=不限）'),
            sa.Column('max_task_mem', sa.Integer(), nullable=False, server_default='0', comment='单任务内存上限 G（0=不限）'),
            sa.Column('max_task_gpu', sa.Integer(), nullable=False, server_default='0', comment='单任务 GPU 上限（0=不限）'),
            sa.Column('max_parallel_cpu', sa.Integer(), nullable=False, server_default='0', comment='并行任务 CPU 总和上限（0=不限）'),
            sa.Column('max_parallel_mem', sa.Integer(), nullable=False, server_default='0', comment='并行任务内存总和上限 G（0=不限）'),
            sa.Column('max_parallel_gpu', sa.Integer(), nullable=False, server_default='0', comment='并行任务 GPU 总和上限（0=不限）'),
            sa.Column('describe', sa.Text(), nullable=True, comment='描述'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.ForeignKeyConstraint(['project_id'], ['project.id']),
            sa.ForeignKeyConstraint(['user_id'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'quota' in inspector.get_table_names():
        op.drop_table('quota')
