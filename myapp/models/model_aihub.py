import json
import os
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from flask_appbuilder import Model
import re
from sqlalchemy import Text

from myapp import app
from sqlalchemy import Column, Integer, String

from flask import Markup, request
from myapp.models.base import MyappModelBase
from myapp.utils.aihub_card import render_card_ops

metadata = Model.metadata
conf = app.config

# aihub 目录下非应用分类（代码根下的基础设施目录）
_AIHUB_NON_APP_DIRS = {'src', 'doc', 'example', 'dataset'}


def aihub_code_root():
    """AIHub 应用代码根目录：默认仓库内 aihub/，可用 AIHUB_CODE_DIR 覆盖（部署挂载场景）。"""
    configured = conf.get('AIHUB_CODE_DIR')
    if configured:
        return configured
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(repo_root, 'aihub')


def aihub_app_file(name, code_root=None):
    """查找仓内真实应用代码 aihub/<分类>/<name>/app.py；不存在返回 None。

    400+ 预训练模型仅存在于目录（无 app.py），不属于可一键操作的真实应用。
    """
    if not name:
        return None
    root = code_root or aihub_code_root()
    if not os.path.isdir(root):
        return None
    for category in sorted(os.listdir(root)):
        if category in _AIHUB_NON_APP_DIRS:
            continue
        candidate = os.path.join(root, category, name, 'app.py')
        if os.path.isfile(candidate):
            return candidate
    return None


class Aihub(Model, MyappModelBase):
    __tablename__ = 'aihub'

    id = Column(Integer, primary_key=True, comment='id主键')
    uuid = Column(String(2000), nullable=True, default='', comment='当前版本的唯一主键')
    status = Column(String(200), nullable=True, default='', comment='状态')
    doc = Column(String(200), nullable=True, default='', comment='文档地址')
    name = Column(String(200), nullable=True, default='', comment='英文名')
    field = Column(String(200), nullable=True, default='', comment='领域')
    scenes = Column(String(200), nullable=True, default='', comment='应用场景')
    type = Column(String(200), nullable=True, default='', comment='类型')
    label = Column(String(200), nullable=True, default='', comment='中文名')
    describe = Column(String(2000), nullable=True, default='', comment='描述')
    source = Column(String(200), nullable=True, default='', comment='来源')
    pic = Column(String(500), nullable=True, default='', comment='示例图片')
    images = Column(String(200), nullable=True, default='', comment='docker镜像')
    dataset = Column(Text, nullable=True, default='', comment='数据集的配置')
    notebook = Column(String(2000), nullable=True, default='', comment='notebook的配置')
    job_template = Column(Text, nullable=True, default='', comment='任务模板参数')
    pipeline = Column(Text, nullable=True, default='', comment='pipeline微调的配置')
    pre_train_model = Column(String(2000), nullable=True, default='', comment='预训练模型地址')
    inference = Column(Text, nullable=True, default='', comment='推理服务的配置')
    service = Column(Text, nullable=True, default='', comment='服务化参数')
    version = Column(String(200), nullable=True, default='', comment='版本')
    hot = Column(Integer, default=1, comment='热度')
    price = Column(Integer, default=1, comment='价格')
    expand = Column(Text, nullable=True, default='{}', comment='扩展参数')

    @property
    def expand_dict(self):
        try:
            value = json.loads(self.expand) if self.expand else {}
            return value if isinstance(value, dict) else {}
        except (TypeError, ValueError):
            return {}

    @property
    def deployed(self):
        """已部署：镜像可用（非空/非占位 xx）且部署状态为 online（卸载时置 offline）。"""
        images = (self.images or '').strip()
        return bool(images and images != 'xx' and self.expand_dict.get('status') == 'online')

    @property
    def operable(self):
        """可一键操作：仓内存在真实 app.py，或已部署（可卸载/体验）。"""
        return bool(aihub_app_file(self.name)) or self.deployed

    @property
    def card(self):

        pic_url = '/static/aihub/deep-learning/' + str(self.name) + '/' + str(self.pic)

        if 'http://' in str(self.pic) or "https://" in str(self.pic):
            pic_url = self.pic

        ops_html = render_card_ops(self.price, self.status, available=self.operable, aihub_id=self.id, deployed=self.deployed)

        return Markup(f'''
<div style="border: 3px solid rgba({'29,152,29,.6' if self.status=='online' else '0,0,0,.2'});border-radius: 3px;">
        <img src="{pic_url}" onerror="this.src='/static/assets/images/aihub_loading.gif'" style="height:200px;width:100%" alt="{self.describe}"/>
    <br>
    <div>
        <div class="p16" alt="{self.describe}">
            <div class="p-r card-popup ellip1">
                { self.label }
                <div class="p-a card-popup-target d-n" style="top:100%;left:0;background:rgba(0,0,0,0.5);color:#fff;border-radius:3px;">{self.describe}</div>
            </div>
        </div>
        <div style="border-top: 1px solid rgba(0,0,0,.06);" class="ptb8 d-f ac jc-b">
{ops_html}
        </div>

    </div>
</div>
''')
