"""add department table and ab_user.department_id (R7 organization structure)

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
Create Date: 2026-12-31

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'f8a9b0c1d2e3'
down_revision = 'e7f8a9b0c1d2'
branch_labels = None
depends_on = None


def upgrade():
    # R7 组织架构：部门层级表 + 用户所属部门
    inspector = sa.inspect(op.get_bind())
    if 'department' not in inspector.get_table_names():
        op.create_table(
            'department',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=False, comment='部门名称'),
            sa.Column('parent_id', sa.Integer(), nullable=True, comment='上级部门 id（空=顶级）'),
            sa.Column('describe', sa.Text(), nullable=True, comment='描述'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.ForeignKeyConstraint(['parent_id'], ['department.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name', name='uq_department_name'),
        )
    if 'ab_user' in inspector.get_table_names():
        existing = {c['name'] for c in inspector.get_columns('ab_user')}
        if 'department_id' not in existing:
            op.add_column(
                'ab_user',
                sa.Column('department_id', sa.Integer(), nullable=True, comment='所属部门 id（空=未分配）'),
            )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'ab_user' in inspector.get_table_names():
        existing = {c['name'] for c in inspector.get_columns('ab_user')}
        if 'department_id' in existing:
            op.drop_column('ab_user', 'department_id')
    if 'department' in inspector.get_table_names():
        op.drop_table('department')
