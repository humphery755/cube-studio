from sqlalchemy import Column, Integer, String, Text, ForeignKey, UniqueConstraint
from flask_appbuilder import Model

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable


class Automl(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'automl'
    __table_args__ = (UniqueConstraint('name', name='uniq_automl_name'),)

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(200), nullable=False, comment='英文名')
    label = Column(String(200), nullable=True, comment='中文名')
    describe = Column(String(2000), nullable=True, comment='描述')
    scene = Column(String(100), nullable=True, comment='自动学习场景')
    project_id = Column(Integer, ForeignKey('project.id'), nullable=True, comment='项目组id')
    user_id = Column(Integer, ForeignKey('ab_user.id'), nullable=True, comment='用户id')
    dataset_path = Column(String(1000), nullable=True, comment='训练数据路径')
    label_column = Column(String(200), nullable=True, comment='标签列')
    time_budget = Column(Integer, nullable=True, comment='搜索时间预算（秒）')
    metric = Column(String(100), nullable=True, comment='优化指标')
    status = Column(String(100), nullable=True, comment='状态')
    pipeline_id = Column(Integer, nullable=True, comment='训练流水线id')
    model_path = Column(String(1000), nullable=True, comment='模型保存目录')
    metrics = Column(Text(), nullable=True, comment='训练结果指标')
    expand = Column(Text(), nullable=True, comment='扩展参数')

    def __repr__(self):
        return self.name
