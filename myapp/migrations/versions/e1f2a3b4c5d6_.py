"""add automl table (auto learning)

Revision ID: e1f2a3b4c5d6
Revises: a0b1c2d3e4f5
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e1f2a3b4c5d6'
down_revision = 'a0b1c2d3e4f5'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if 'automl' not in inspector.get_table_names():
        op.create_table(
            'automl',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=False, comment='英文名'),
            sa.Column('label', sa.String(length=200), nullable=True, comment='中文名'),
            sa.Column('describe', sa.String(length=2000), nullable=True, comment='描述'),
            sa.Column('scene', sa.String(length=100), nullable=True, comment='自动学习场景'),
            sa.Column('project_id', sa.Integer(), nullable=True, comment='项目组id'),
            sa.Column('user_id', sa.Integer(), nullable=True, comment='用户id'),
            sa.Column('dataset_path', sa.String(length=1000), nullable=True, comment='训练数据路径'),
            sa.Column('label_column', sa.String(length=200), nullable=True, comment='标签列'),
            sa.Column('time_budget', sa.Integer(), nullable=True, comment='搜索时间预算（秒）'),
            sa.Column('metric', sa.String(length=100), nullable=True, comment='优化指标'),
            sa.Column('status', sa.String(length=100), nullable=True, comment='状态'),
            sa.Column('pipeline_id', sa.Integer(), nullable=True, comment='训练流水线id'),
            sa.Column('model_path', sa.String(length=1000), nullable=True, comment='模型保存目录'),
            sa.Column('metrics', sa.Text(), nullable=True, comment='训练结果指标'),
            sa.Column('expand', sa.Text(), nullable=True, comment='扩展参数'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.ForeignKeyConstraint(['project_id'], ['project.id']),
            sa.ForeignKeyConstraint(['user_id'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name', name='uniq_automl_name'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'automl' in inspector.get_table_names():
        op.drop_table('automl')
