from flask_appbuilder import Model
from flask import Markup
from sqlalchemy import Column, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from myapp import app
from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable, ImportMixin

conf = app.config

# 可视化模型定义（DOC-23）：选择网络模型引擎，在画布上按 DAG 上下游关系编排网络结构。
# workflow 8 选 1（默认 CNN）；dag_json 存画布编排的层与连接，config 存全局配置；
# 构建/导出由 view_model_define 调用 ONNX 构建（utils/model_define_onnx.py），本表只存定义。
MODEL_DEFINE_WORKFLOWS = ['CNN', 'DNN', 'RNN', 'LSTM', 'GRU', 'Autoencoder', 'Transformer', 'GNN']


class Model_Define(Model, ImportMixin, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'model_define'

    id = Column(Integer, primary_key=True, comment='id主键')
    name = Column(String(100), nullable=False, unique=True, comment='英文名')
    describe = Column(String(1000), nullable=True, default='', comment='描述')
    project_id = Column(Integer, ForeignKey('project.id'), nullable=False, comment='项目组id')
    project = relationship('Project', foreign_keys=[project_id], lazy='selectin')
    workflow = Column(String(200), nullable=False, default='CNN', comment='网络模型引擎')
    dag_json = Column(Text, nullable=True, default='{}', comment='网络结构的上下游关系')
    config = Column(Text, nullable=True, default='{}', comment='模型全局配置')
    expand = Column(Text, nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.name or str(self.id)

    @property
    def model_define_url(self):
        url = '/model_define_modelview/api/web/' + str(self.id)
        return Markup(f'<a href="{url}">{self.describe or self.name}</a>')
