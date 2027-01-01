"""add chat_plugin table (WP-J3 Agent configuration)

Revision ID: f3e2d1c0b9a8
Revises: f8a9b0c1d2e3
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'f3e2d1c0b9a8'
down_revision = 'e1f2a3b4c5d6'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if 'chat_plugin' not in inspector.get_table_names():
        op.create_table(
            'chat_plugin',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=False, comment='Agent 英文名'),
            sa.Column('describe', sa.String(length=2000), nullable=False, comment='Agent 描述'),
            sa.Column('chat_id', sa.Integer(), nullable=True, comment='绑定的对话场景 id'),
            sa.Column('system_prompt', sa.Text(), nullable=True, comment='系统提示词'),
            sa.Column('tools', sa.Text(), nullable=True, comment='启用工具列表 JSON'),
            sa.Column('enabled', sa.Boolean(), nullable=False, comment='是否启用'),
            sa.Column('expand', sa.Text(), nullable=True, comment='扩展参数'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.ForeignKeyConstraint(['chat_id'], ['chat.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name', name='uniq_chat_plugin_name'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'chat_plugin' in inspector.get_table_names():
        op.drop_table('chat_plugin')
