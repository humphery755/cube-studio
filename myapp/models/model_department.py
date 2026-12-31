from flask_appbuilder import Model
from sqlalchemy import Column, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable

# 组织架构（L29-1 残留）：部门层级（parent_id 自引用）+ 成员归属（MyUser.department_id）。
# name 唯一；parent_id 为空=顶级部门；path 为「总部/研发/平台组」形式。


class Department(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'department'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), nullable=False, unique=True, comment='部门名称')
    parent_id = Column(Integer, ForeignKey('department.id'), nullable=True, comment='上级部门 id（空=顶级）')
    parent = relationship('Department', remote_side=[id], foreign_keys=[parent_id])
    describe = Column(Text, default='', comment='描述')
    expand = Column(Text(65536), nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @property
    def path(self):
        names = []
        node = self
        seen = set()
        while node is not None and node.id not in seen:
            seen.add(node.id)
            names.append(node.name or '')
            node = node.parent
        return '/'.join(reversed(names))

    @property
    def member_count(self):
        from myapp import db
        from myapp.security import MyUser
        return db.session.query(MyUser).filter_by(department_id=self.id).count()
