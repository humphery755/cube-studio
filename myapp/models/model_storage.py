from flask_babel import lazy_gettext as _
from flask_appbuilder import Model
from myapp import app
from sqlalchemy import String, Column, Integer, Text
from myapp.models.helpers import AuditMixinNullable
from myapp.models.base import MyappModelBase
from sqlalchemy import UniqueConstraint

metadata = Model.metadata
conf = app.config


# 存储盘：平台侧管理「声明」，制备归 StorageClass/provisioner（04-管理.md G2-2）
# 类型首版 pvc/nfs 两类；cfs/oss/cos/glusterfs/cephfs/s3 为按需档，不进表单 choices（避免死选项）
class Storage(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'storage'
    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(100), nullable=False, comment='名称（pvc 时即 claimName）')
    describe = Column(String(500), nullable=False, default='', comment='描述')
    type = Column(String(20), nullable=False, default='pvc', comment='类型：pvc/nfs')
    capacity = Column(String(100), nullable=False, default='', comment='容量，如 100Gi')
    server = Column(String(200), nullable=False, default='', comment='nfs server 地址')
    path = Column(String(200), nullable=False, default='', comment='nfs 导出路径')
    mount_path = Column(String(200), nullable=False, default='', comment='容器内挂载点，空则默认 /mnt/<名称>')
    expand = Column(Text(65536), nullable=True, comment='扩展参数')

    __table_args__ = (
        UniqueConstraint('name'),
    )

    def __repr__(self):
        return self.name

    @property
    def full_path(self):
        # nfs 卷源：server/path；pvc 卷源：name
        if self.type == 'nfs':
            return '%s%s' % (self.server, self.path)
        return self.name
