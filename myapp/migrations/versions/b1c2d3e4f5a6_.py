"""add invoice table and quota history-sum columns (WP-B1 billing)

Revision ID: b1c2d3e4f5a6
Revises: a0b1c2d3e4f5
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'b1c2d3e4f5a6'
down_revision = 'a0b1c2d3e4f5'
branch_labels = None
depends_on = None

HISTORY_COLUMNS = (
    ('max_history_cpu', '历史任务 CPU 总和上限（本自然月资源小时，0=不限）'),
    ('max_history_mem', '历史任务内存总和上限（本自然月资源小时 G，0=不限）'),
    ('max_history_gpu', '历史任务 GPU 总和上限（本自然月资源小时，0=不限）'),
)


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if 'invoice' not in tables:
        op.create_table(
            'invoice',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('apply_date', sa.String(length=200), nullable=True, comment='申请时间'),
            sa.Column('content', sa.String(length=200), nullable=True, comment='开票内容'),
            sa.Column('header', sa.String(length=200), nullable=True, comment='发票抬头'),
            sa.Column('amount', sa.String(length=200), nullable=True, comment='发票金额'),
            sa.Column('method', sa.String(length=200), nullable=True, comment='开票方式'),
            sa.Column('property', sa.String(length=2000), nullable=True, comment='发票性质'),
            sa.Column('status', sa.String(length=200), nullable=True, comment='状态'),
            sa.Column('rejection', sa.String(length=200), nullable=True, comment='驳回原因'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )
    if 'quota' in tables:
        existing = {c['name'] for c in inspector.get_columns('quota')}
        for name, comment in HISTORY_COLUMNS:
            if name not in existing:
                op.add_column('quota', sa.Column(name, sa.Integer(), nullable=False,
                                                 server_default='0', comment=comment))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'quota' in inspector.get_table_names():
        existing = {c['name'] for c in inspector.get_columns('quota')}
        for name, _comment in HISTORY_COLUMNS:
            if name in existing:
                op.drop_column('quota', name)
    if 'invoice' in inspector.get_table_names():
        op.drop_table('invoice')
