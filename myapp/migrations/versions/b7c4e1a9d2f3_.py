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
    op.add_column('service_pipeline', sa.Column('config', sa.Text(length=65536), nullable=True, comment='服务流配置'))
    # MySQL 的 TEXT 列不宜 server_default，显式回填存量行，避免 /config/ 端点 json.loads(None)
    op.execute("UPDATE service_pipeline SET config='{}' WHERE config IS NULL")


def downgrade():
    op.drop_column('service_pipeline', 'config')
