"""add model_define table (visual model definition, DOC-23)

Revision ID: d1e2f3a4b5c6
Revises: a0b1c2d3e4f5
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'd1e2f3a4b5c6'
down_revision = 'c1d2e3f4a5b6'
branch_labels = None
depends_on = None


def upgrade():
    # 可视化模型定义表：name 唯一英文名、workflow 网络引擎（8 选 1，默认 CNN）、dag_json/config 编排结果
    inspector = sa.inspect(op.get_bind())
    if 'model_define' not in inspector.get_table_names():
        op.create_table(
            'model_define',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=100), nullable=False, comment='英文名'),
            sa.Column('describe', sa.String(length=1000), nullable=True, comment='描述'),
            sa.Column('project_id', sa.Integer(), nullable=False, comment='项目组id'),
            sa.Column('workflow', sa.String(length=200), nullable=False, server_default='CNN', comment='网络模型引擎'),
            sa.Column('dag_json', sa.Text(), nullable=True, comment='网络结构的上下游关系'),
            sa.Column('config', sa.Text(), nullable=True, comment='模型全局配置'),
            sa.Column('expand', sa.Text(), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='修改时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='修改人'),
            sa.ForeignKeyConstraint(['project_id'], ['project.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if 'model_define' in inspector.get_table_names():
        op.drop_table('model_define')
