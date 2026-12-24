"""backfill pipeline.priority NULL to 'high'

Revision ID: c3d4e5f6a7b8
Revises: a1c2d3e4f5a6
Create Date: 2026-12-16

"""
from alembic import op

# revision identifiers, used by Alembic.
revision = 'c3d4e5f6a7b8'
down_revision = 'a1c2d3e4f5a6'
branch_labels = None
depends_on = None


def upgrade():
    # 8feab47444dc 给 pipeline 加 priority 列时 nullable 无默认，存量行为 NULL；
    # make_workflow_yaml 的 PRIORITY_MAP[pipeline.priority] 对 NULL 直接 KeyError 会打断全部存量 run，
    # 回填默认档 'high'（先例：b7c4e1a9d2f3 对 service_pipeline.config 同型回填）。
    op.execute("UPDATE pipeline SET priority='high' WHERE priority IS NULL")


def downgrade():
    # 回填不可精确逆推（无法区分迁移前就是 NULL 的行与本来就是 'high' 的行），对称置 NULL 记档。
    op.execute("UPDATE pipeline SET priority=NULL WHERE priority='high'")
