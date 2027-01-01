import re
import shutil
import time

from flask_appbuilder.baseviews import expose_api
from wtforms.validators import Regexp, Length, DataRequired

from myapp.views.baseSQLA import MyappSQLAInterface as SQLAInterface
import urllib.parse
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from myapp import app, appbuilder, db, event_logger
from wtforms import SelectField, StringField
from flask_appbuilder.fieldwidgets import Select2Widget, BS3TextFieldWidget
from myapp.models.model_job import Images, Job_Template, Repository
from myapp.models.model_team import Project, Project_User
from myapp.models.model_serving import InferenceService
from flask import abort, g, make_response, Markup, jsonify, request
import random, pysnooper, os

from .baseApi import (
    MyappModelRestApi
)
from flask import (
    flash,
    redirect
)
from .base import (
    MyappFilter,
)
from myapp.models.model_aihub import Aihub
from myapp.models.model_notebook import Notebook
from myapp.utils import core
from myapp.utils.py.py_k8s import K8s
from flask_appbuilder import expose
import datetime, json

from myapp.forms import MyBS3TextAreaFieldWidget

conf = app.config



# 获取某类project分组
class Aihub_Filter(MyappFilter):
    # @pysnooper.snoop()
    def apply(self, query, value):
        return query.filter(self.model.field == value)


class Aihub_base():
    label_title = _('aihub应用')
    datamodel = SQLAInterface(Aihub)
    base_permissions = ['can_show','can_list']
    base_order = ("hot", "desc")
    order_columns = ['id']
    search_columns = ['describe', 'label', 'name', 'scenes','expand']
    list_columns = ['card']
    page_size = 100

    spec_label_columns = {
        "card": _("信息"),
        "label": _("中文名"),
        "pic": _("图片地址"),
        "dataset": _("数据集配置"),
        "notebook": _("在线开发配置"),
        "pipeline": _("在线微调配置"),
        "inference": _("在线部署配置"),
    }

    edit_form_extra_fields = {
        "field": SelectField(
            label= _('AI领域'),
            description= _('AI领域'),
            widget=Select2Widget(),
            default='',
            choices = [[_(x), _(x)] for x in ['机器视觉', "听觉", "自然语言", '多模态', "大模型"]],
        ),
    }


    def post_list(self,items):
        flash('AIHub内容使用，请使用<a target="_blank" href="https://github.com/data-infra/cube-studio/blob/main/README.md">商业版</a>',category='success')
        return items


    # ---- 一键操作（AIHub 运行时）：开发 / 微调 / 部署 web / 卸载 / 体验 / 应用登记 ----
    def _aihub_or_404(self, aihub_id):
        aihub = db.session.query(Aihub).filter_by(id=aihub_id).first()
        if not aihub:
            abort(404, description='AIHub 应用不存在: %s' % aihub_id)
        return aihub

    def _abort_by_error(self, error):
        if isinstance(error, PermissionError):
            abort(403, description=str(error))
        if isinstance(error, ValueError):
            abort(400, description=str(error))
        abort(500, description=str(error))

    @expose('/notebook/<int:aihub_id>', methods=['GET', 'POST'])
    def aihub_notebook(self, aihub_id):
        from myapp.utils import aihub_actions
        aihub = self._aihub_or_404(aihub_id)
        try:
            notebook = aihub_actions.create_notebook(aihub, g.user)
        except (PermissionError, ValueError, RuntimeError) as e:
            self._abort_by_error(e)
        flash('已创建在线开发 Notebook：%s' % notebook.name, category='success')
        return redirect(conf.get('MODEL_URLS', {}).get('notebook', '/'))

    @expose('/train/<int:aihub_id>', methods=['GET', 'POST'])
    def aihub_train(self, aihub_id):
        from myapp.utils import aihub_actions
        aihub = self._aihub_or_404(aihub_id)
        try:
            pipeline = aihub_actions.create_train_pipeline(aihub, g.user)
        except (PermissionError, ValueError, RuntimeError) as e:
            self._abort_by_error(e)
        flash('已创建微调流水线', category='success')
        return redirect('/pipeline_modelview/api/web/%s' % pipeline.id)

    @expose('/service/<int:aihub_id>', methods=['GET', 'POST'])
    def aihub_service(self, aihub_id):
        from myapp.utils import aihub_actions
        aihub = self._aihub_or_404(aihub_id)
        try:
            aihub_actions.deploy_web(aihub, g.user)
            target = aihub_actions.pod_search_url(aihub.name)
        except (PermissionError, ValueError, RuntimeError) as e:
            self._abort_by_error(e)
        flash('已提交部署：%s' % aihub.name, category='success')
        return redirect(target)

    @expose('/service/delete/<int:aihub_id>', methods=['GET'])
    def aihub_service_delete(self, aihub_id):
        from myapp.utils import aihub_actions
        aihub = self._aihub_or_404(aihub_id)
        try:
            aihub_actions.uninstall_web(aihub, g.user)
            target = aihub_actions.pod_search_url(aihub.name)
        except (PermissionError, ValueError, RuntimeError) as e:
            self._abort_by_error(e)
        flash('已卸载应用：%s' % aihub.name, category='success')
        return redirect(target)

    @expose('/web/<int:aihub_id>', methods=['GET'])
    def aihub_web(self, aihub_id):
        from myapp.utils import aihub_actions
        aihub = self._aihub_or_404(aihub_id)
        try:
            url = aihub_actions.web_url(aihub)
        except ValueError as e:
            self._abort_by_error(e)
        return redirect(url)

    @expose('/register', methods=['POST'])
    def aihub_register(self):
        from myapp.utils import aihub_actions
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return make_response(jsonify({'status': 1, 'message': '请求体必须是 JSON 对象', 'result': {}}), 400)
        try:
            aihub = aihub_actions.upsert_aihub_card(data)
        except ValueError as e:
            return make_response(jsonify({'status': 1, 'message': str(e), 'result': {}}), 400)
        return jsonify({'status': 0, 'message': 'success',
                        'result': {'id': aihub.id, 'uuid': aihub.uuid, 'name': aihub.name}})

class Aihub_visual_Api(Aihub_base, MyappModelRestApi):
    route_base = '/model_market/visual/api'
    base_filters = [["id", Aihub_Filter, __('机器视觉')]]

    # @pysnooper.snoop()
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {
            "card_width": '23%',
            "card_heigh": '250px'
        }


appbuilder.add_api(Aihub_visual_Api)


class Aihub_voice_Api(Aihub_base, MyappModelRestApi):
    route_base = '/model_market/voice/api'
    base_filters = [["id", Aihub_Filter, __('听觉')]]

    # @pysnooper.snoop()
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {
            "card_width": '23%',
            "card_heigh": '250px'
        }

appbuilder.add_api(Aihub_voice_Api)


class Aihub_language_Api(Aihub_base, MyappModelRestApi):
    route_base = '/model_market/language/api'
    base_filters = [["id", Aihub_Filter, __('自然语言')]]

    # @pysnooper.snoop()
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {
            "card_width": '23%',
            "card_heigh": '250px'
        }

appbuilder.add_api(Aihub_language_Api)


class Aihub_multimodal_Api(Aihub_base, MyappModelRestApi):
    route_base = '/model_market/multimodal/api'
    base_filters = [["id", Aihub_Filter, __('多模态')]]

    # @pysnooper.snoop()
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {
            "card_width": '23%',
            "card_heigh": '250px'
        }

appbuilder.add_api(Aihub_multimodal_Api)


class Aihub_common_Api(Aihub_base, MyappModelRestApi):
    route_base = '/model_market/aigc/api'
    base_filters = [["id", Aihub_Filter, __('大模型')]]

    # @pysnooper.snoop()
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {
            "card_width": '23%',
            "card_heigh": '250px'
        }

appbuilder.add_api(Aihub_common_Api)


class Aihub_Api(Aihub_base, MyappModelRestApi):
    route_base = '/model_market/all/api'

    # 全部应用菜单（home.py model_all）以卡片形态渲染，对齐五个分类市场
    def add_more_info(self, response, **kwargs):
        response['list_ui_type'] = 'card'
        response['list_ui_args'] = {
            "card_width": '23%',
            "card_heigh": '250px'
        }


appbuilder.add_api(Aihub_Api)
