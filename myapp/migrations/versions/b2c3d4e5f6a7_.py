"""add rental_instance and storage_lease tables (compute / storage rental)

Revision ID: b2c3d4e5f6a7
Revises: a0b1c2d3e4f5
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'b2c3d4e5f6a7'
down_revision = 'a0b1c2d3e4f5'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if 'rental_instance' not in tables:
        op.create_table(
            'rental_instance',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('rental_type', sa.String(length=50), nullable=False, comment='租赁类型：single_gpu/whole_machine'),
            sa.Column('charge_mode', sa.String(length=50), nullable=False, comment='计费方式：on_demand/daily'),
            sa.Column('price_per_hour', sa.Float(), nullable=False, comment='每小时单价（按量计费）'),
            sa.Column('price_text', sa.String(length=200), nullable=False, comment='价格描述文本'),
            sa.Column('auto_renew', sa.Boolean(), nullable=False, comment='是否自动续费'),
            sa.Column('image_category', sa.String(length=50), nullable=False, comment='镜像类目：ide/dev/model_market/inference/custom'),
            sa.Column('image_config', sa.Text(), nullable=True, comment='镜像配置 JSON'),
            sa.Column('resource_cpu', sa.String(length=100), nullable=False, comment='申请 CPU'),
            sa.Column('resource_memory', sa.String(length=100), nullable=False, comment='申请内存'),
            sa.Column('resource_gpu', sa.String(length=100), nullable=False, comment='申请 GPU'),
            sa.Column('status', sa.String(length=50), nullable=False, comment='状态：created/running/stopped/released'),
            sa.Column('pod_name', sa.String(length=200), nullable=False, comment='Pod 名称'),
            sa.Column('namespace', sa.String(length=200), nullable=False, comment='命名空间'),
            sa.Column('host', sa.String(length=200), nullable=False, comment='入口域名'),
            sa.Column('url', sa.String(length=500), nullable=False, comment='访问地址'),
            sa.Column('ssh_host', sa.String(length=200), nullable=False, comment='SSH 主机'),
            sa.Column('ssh_port', sa.Integer(), nullable=False, comment='SSH 端口'),
            sa.Column('ssh_user', sa.String(length=100), nullable=False, comment='SSH 用户'),
            sa.Column('ssh_password', sa.String(length=200), nullable=False, comment='SSH 密码'),
            sa.Column('storage_lease_id', sa.String(length=200), nullable=False, comment='绑定的共享盘（预留）'),
            sa.Column('start_time', sa.String(length=200), nullable=False, comment='最近开机时间'),
            sa.Column('stop_time', sa.String(length=200), nullable=False, comment='最近关机时间'),
            sa.Column('release_time', sa.String(length=200), nullable=False, comment='释放时间'),
            sa.Column('expand', sa.Text(), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='更新人'),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )
    if 'storage_lease' not in tables:
        op.create_table(
            'storage_lease',
            sa.Column('id', sa.Integer(), nullable=False, comment='id主键'),
            sa.Column('name', sa.String(length=200), nullable=False, comment='名称'),
            sa.Column('user_id', sa.Integer(), nullable=True, comment='用户id'),
            sa.Column('cluster', sa.String(length=200), nullable=False, comment='集群'),
            sa.Column('is_workspace', sa.Boolean(), nullable=False, comment='是否用户 workspace'),
            sa.Column('size', sa.Float(), nullable=False, comment='容量（GB）'),
            sa.Column('mount_path', sa.String(length=300), nullable=False, comment='容器内挂载点'),
            sa.Column('pvc_name', sa.String(length=200), nullable=False, comment='PVC 名称 storagelease-{id}'),
            sa.Column('status', sa.String(length=50), nullable=False, comment='状态：active/released'),
            sa.Column('expand', sa.Text(), nullable=True, comment='扩展参数'),
            sa.Column('created_on', sa.DateTime(), nullable=True, comment='创建时间'),
            sa.Column('changed_on', sa.DateTime(), nullable=True, comment='更新时间'),
            sa.Column('created_by_fk', sa.Integer(), nullable=True, comment='创建人'),
            sa.Column('changed_by_fk', sa.Integer(), nullable=True, comment='更新人'),
            sa.ForeignKeyConstraint(['user_id'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['created_by_fk'], ['ab_user.id']),
            sa.ForeignKeyConstraint(['changed_by_fk'], ['ab_user.id']),
            sa.PrimaryKeyConstraint('id'),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if 'storage_lease' in tables:
        op.drop_table('storage_lease')
    if 'rental_instance' in tables:
        op.drop_table('rental_instance')
