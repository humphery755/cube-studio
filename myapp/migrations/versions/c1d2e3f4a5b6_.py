"""add label studio platform management tables (label_project/assignment/review/quality)

Revision ID: c1d2e3f4a5b6
Revises: a0b1c2d3e4f5
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'c1d2e3f4a5b6'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def _audit_columns():
    return [
        sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
        sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='更新人'),
        sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
        sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
    ]


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if 'label_project' not in tables:
        op.create_table(
            'label_project',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('ls_project_id', sa.Integer(), nullable=False, comment='Label Studio 项目 id'),
            sa.Column('project_id', sa.Integer(), nullable=True, comment='平台项目组 id（权限隔离范围）'),
            sa.Column('title', sa.String(length=200), nullable=False, server_default='', comment='标注项目名称（LS 同步缓存）'),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='annotating',
                      comment='平台侧项目状态：annotating/paused/completed'),
            sa.Column('task_number', sa.Integer(), nullable=False, server_default='0', comment='任务总数缓存'),
            sa.Column('finished_task_number', sa.Integer(), nullable=False, server_default='0', comment='已完成任务数缓存'),
            sa.Column('last_synced_on', sa.DateTime(), nullable=True, comment='最近一次同步 LS 状态的时间'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['project_id'], ['project.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('ls_project_id', name='uq_label_project_ls_project_id'),
        )
    if 'label_assignment' not in tables:
        op.create_table(
            'label_assignment',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('ls_project_id', sa.Integer(), nullable=False, comment='Label Studio 项目 id'),
            sa.Column('ls_task_id', sa.Integer(), nullable=False, comment='Label Studio 任务 id'),
            sa.Column('assignee_id', sa.Integer(), nullable=False, comment='平台指派用户 id'),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='assigned',
                      comment='分配状态：assigned/in_progress/submitted/reviewed'),
            sa.Column('due_date', sa.DateTime(), nullable=True, comment='截止时间'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['assignee_id'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('ls_project_id', 'ls_task_id', name='uq_label_assignment_project_task'),
        )
        op.create_index('ix_label_assignment_ls_project_id', 'label_assignment', ['ls_project_id'])
        op.create_index('ix_label_assignment_ls_task_id', 'label_assignment', ['ls_task_id'])
    if 'label_review' not in tables:
        op.create_table(
            'label_review',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('ls_project_id', sa.Integer(), nullable=False, comment='Label Studio 项目 id'),
            sa.Column('ls_task_id', sa.Integer(), nullable=False, comment='Label Studio 任务 id'),
            sa.Column('ls_annotation_id', sa.Integer(), nullable=True, comment='Label Studio 标注 id'),
            sa.Column('assignee_id', sa.Integer(), nullable=False, comment='被审核的标注人用户 id'),
            sa.Column('reviewer_id', sa.Integer(), nullable=False, comment='审核员用户 id'),
            sa.Column('decision', sa.String(length=32), nullable=False, comment='审核结论：approved/rejected'),
            sa.Column('score', sa.Float(), nullable=True, comment='质量得分（0-100）'),
            sa.Column('comment', sa.Text(), nullable=True, comment='审核意见'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['assignee_id'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['reviewer_id'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_label_review_ls_project_id', 'label_review', ['ls_project_id'])
        op.create_index('ix_label_review_ls_task_id', 'label_review', ['ls_task_id'])
    if 'label_quality' not in tables:
        op.create_table(
            'label_quality',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('ls_project_id', sa.Integer(), nullable=False, comment='Label Studio 项目 id'),
            sa.Column('user_id', sa.Integer(), nullable=False, comment='标注用户 id'),
            sa.Column('submitted_count', sa.Integer(), nullable=False, server_default='0', comment='已提交任务数'),
            sa.Column('approved_count', sa.Integer(), nullable=False, server_default='0', comment='审核通过数'),
            sa.Column('rejected_count', sa.Integer(), nullable=False, server_default='0', comment='审核驳回数'),
            sa.Column('avg_score', sa.Float(), nullable=False, server_default='0', comment='平均得分（0-100）'),
            sa.Column('last_calculated_on', sa.DateTime(), nullable=True, comment='最近重算时间'),
            sa.Column('expand', sa.Text(length=65536), nullable=True, comment='扩展参数'),
            *_audit_columns(),
            sa.ForeignKeyConstraint(['user_id'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('ls_project_id', 'user_id', name='uq_label_quality_project_user'),
        )
        op.create_index('ix_label_quality_ls_project_id', 'label_quality', ['ls_project_id'])


def downgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    for table in ('label_quality', 'label_review', 'label_assignment', 'label_project'):
        if table in tables:
            op.drop_table(table)
