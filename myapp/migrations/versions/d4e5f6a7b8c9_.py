"""dataset/model 同名同版本唯一约束（拒绝重复登记）

Revision ID: d4e5f6a7b8c9
Revises: a1c2d3e4f5a6
Create Date: 2026-12-25

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'd4e5f6a7b8c9'
down_revision = 'a1c2d3e4f5a6'
branch_labels = None
depends_on = None

# (表名, 唯一约束名)
UNIQUE_INDEXES = (
    ('dataset', 'uniq_dataset_name_version'),
    ('model', 'uniq_model_name_version'),
)


def _dedupe(table):
    """清理存量同名同版本重复行：保留 id 最大（最新）的一条。

    列表页 pre_list_res 本就折叠隐藏旧记录，删旧不改变用户可见的最新记录。
    name/version 为空的记录不参与去重（唯一索引允许多个 NULL）。
    """
    op.execute(
        "DELETE FROM %s WHERE name IS NOT NULL AND version IS NOT NULL AND id NOT IN ("
        " SELECT keep_id FROM ("
        "  SELECT MAX(id) AS keep_id FROM %s"
        "  WHERE name IS NOT NULL AND version IS NOT NULL"
        "  GROUP BY name, version"
        " ) AS t"
        ")" % (table, table)
    )


def upgrade():
    for table, uniq in UNIQUE_INDEXES:
        _dedupe(table)
        with op.batch_alter_table(table) as batch_op:
            batch_op.create_unique_constraint(uniq, ['name', 'version'])


def downgrade():
    for table, uniq in UNIQUE_INDEXES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(uniq, type_='unique')
