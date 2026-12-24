"""add service_pipeline config column

Revision ID: b7c4e1a9d2f3
Revises: 40e1215ccbd6
Create Date: 2026-12-15

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'b7c4e1a9d2f3'
down_revision = '40e1215ccbd6'
branch_labels = None
depends_on = None


def upgrade():
    # 迁移链里 c347941bd412 把 service_pipeline 删掉了（上游自弃服务流水线），新库上这张表不存在；
    # 本仓库恢复了该功能，所以这里在表缺失时按当前模型重建（含 config 列）。
    inspector = sa.inspect(op.get_bind())
    if 'service_pipeline' not in inspector.get_table_names():
        op.create_table(
            'service_pipeline',
            sa.Column('created_on', sa.DateTime(), nullable=True),
            sa.Column('changed_on', sa.DateTime(), nullable=True),
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('name', sa.String(length=100), nullable=False),
            sa.Column('describe', sa.String(length=200), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('dag_json', sa.Text(), nullable=False),
            sa.Column('namespace', sa.String(length=100), nullable=True),
            sa.Column('env', sa.String(length=500), nullable=True),
            sa.Column('run_id', sa.String(length=100), nullable=True),
            sa.Column('node_selector', sa.String(length=100), nullable=True),
            sa.Column('images', sa.String(length=200), nullable=False),
            sa.Column('working_dir', sa.String(length=100), nullable=True),
            sa.Column('command', sa.String(length=1000), nullable=True),
            sa.Column('volume_mount', sa.String(length=2000), nullable=True),
            sa.Column('image_pull_policy', sa.Enum('Always', 'IfNotPresent', name='image_pull_policy'), nullable=False),
            sa.Column('replicas', sa.Integer(), nullable=True),
            sa.Column('resource_memory', sa.String(length=100), nullable=True),
            sa.Column('resource_cpu', sa.String(length=100), nullable=True),
            sa.Column('resource_gpu', sa.String(length=100), nullable=True),
            sa.Column('parallelism', sa.Integer(), nullable=False),
            sa.Column('alert_status', sa.String(length=100), nullable=True),
            sa.Column('alert_user', sa.String(length=300), nullable=True),
            sa.Column('expand', sa.Text(length=65536), nullable=True),
            sa.Column('parameter', sa.Text(length=65536), nullable=True),
            sa.Column('config', sa.Text(length=65536), nullable=True, comment='服务流配置'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['project_id'], ['project.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name'),
        )
    elif 'config' not in {c['name'] for c in inspector.get_columns('service_pipeline')}:
        op.add_column('service_pipeline', sa.Column('config', sa.Text(length=65536), nullable=True, comment='服务流配置'))
    # MySQL 的 TEXT 列不宜 server_default，显式回填存量行，避免 /config/ 端点 json.loads(None)
    op.execute("UPDATE service_pipeline SET config='{}' WHERE config IS NULL")


def downgrade():
    op.drop_column('service_pipeline', 'config')
