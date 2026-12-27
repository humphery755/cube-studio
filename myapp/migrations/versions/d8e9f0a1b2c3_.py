"""add message table (G3-2 报警消息记录)

Revision ID: d8e9f0a1b2c3
Revises: c3d4e5f6a7b8
Create Date: 2026-12-27

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'd8e9f0a1b2c3'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


def upgrade():
    # guard 幂等（先例：b7c4e1a9d2f3 对 service_pipeline 的表缺失重建）；dev 库由脚本直接建表
    inspector = sa.inspect(op.get_bind())
    if 'message' not in inspector.get_table_names():
        op.create_table(
            'message',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('level', sa.String(length=20), nullable=False, server_default='info',
                      comment='级别：info/warning/error'),
            sa.Column('title', sa.String(length=200), nullable=False, server_default='', comment='标题'),
            sa.Column('message', sa.Text(), nullable=False, comment='内容'),
            sa.Column('source', sa.String(length=100), nullable=False, server_default='', comment='来源'),
            sa.Column('receiver', sa.String(length=100), nullable=False, server_default='', comment='接收人'),
            sa.Column('unread', sa.Boolean(), nullable=True, comment='是否未读'),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='success',
                      comment='推送状态'),
            sa.Column('err_msg', sa.Text(length=2000), nullable=True, comment='失败原因'),
            sa.Column('link', sa.String(length=500), nullable=True, comment='跳转链接'),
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
    if 'message' in inspector.get_table_names():
        op.drop_table('message')