"""add pod metering and bill tables (billing foundation)

Revision ID: a0b1c2d3e4f5
Revises: f8a9b0c1d2e3
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a0b1c2d3e4f5'
down_revision = 'f8a9b0c1d2e3'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if 'pod' not in tables:
        op.create_table(
            'pod',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=True, comment='名称'),
            sa.Column('cluster', sa.String(length=200), nullable=True, comment='集群'),
            sa.Column('namespace', sa.String(length=200), nullable=True, comment='命名空间'),
            sa.Column('project_id', sa.Integer(), nullable=True, comment='项目组id'),
            sa.Column('user_id', sa.Integer(), nullable=True, comment='用户id'),
            sa.Column('labels', sa.String(length=2000), nullable=True, comment='标签'),
            sa.Column('annotations', sa.String(length=2000), nullable=True, comment='注释'),
            sa.Column('node_selector', sa.String(length=200), nullable=True, comment='机型'),
            sa.Column('status', sa.String(length=200), nullable=True, comment='状态'),
            sa.Column('org', sa.String(length=200), nullable=True, comment='资源组'),
            sa.Column('pod_type', sa.String(length=200), nullable=True, comment='pod类型'),
            sa.Column('host', sa.String(length=200), nullable=True, comment='主机ip'),
            sa.Column('resource', sa.String(length=200), nullable=True, comment='资源申请 JSON：cpu/memory/gpu'),
            sa.Column('start_time', sa.String(length=200), nullable=True, comment='开始时间'),
            sa.Column('end_time', sa.String(length=200), nullable=True, comment='结束时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='修改时间'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            sa.ForeignKeyConstraint(['project_id'], ['project.id']),
            sa.ForeignKeyConstraint(['user_id'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )
    if 'bill' not in tables:
        op.create_table(
            'bill',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('user_id', sa.Integer(), nullable=True, comment='用户id'),
            sa.Column('bill_id', sa.String(length=200), nullable=True, comment='订单id'),
            sa.Column('status', sa.String(length=200), nullable=True, comment='状态'),
            sa.Column('date', sa.String(length=200), nullable=True, comment='日期'),
            sa.Column('amount', sa.String(length=200), nullable=True, comment='金额'),
            sa.Column('discount_amount', sa.String(length=200), nullable=True, comment='优惠'),
            sa.Column('voucher', sa.String(length=200), nullable=True, comment='代金券抵扣'),
            sa.Column('balance_payment', sa.String(length=200), nullable=True, comment='余额支付'),
            sa.Column('details', sa.String(length=2000), nullable=True, comment='pod明细'),
            sa.Column('expand', sa.Text(), nullable=True, comment='扩展参数'),
            sa.ForeignKeyConstraint(['user_id'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if 'bill' in tables:
        op.drop_table('bill')
    if 'pod' in tables:
        op.drop_table('pod')
