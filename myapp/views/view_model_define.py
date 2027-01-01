"""可视化模型定义接口（DOC-23）：/model_define_modelview/api CRUD + 画布编排配置/模板/导出。

平台侧只做胶水：model_define 表存 name/workflow/dag_json/config；画布层模板按 8 种网络引擎给出
（utils/model_define_onnx.py:template_list_for_engine）；提交时校验 DAG 并用 ONNX（onnx.helper）构建/导出模型，
产物落 MODEL_DEFINE_EXPORT_DIR（默认 /data/k8s/kubeflow/global/model_define/<name>/model.onnx），校验结果写入 expand。
"""
import datetime
import hashlib
import json
import os
import urllib.parse

from flask import g, jsonify, redirect, request
from flask_appbuilder.baseviews import expose_api
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from flask_appbuilder.fieldwidgets import BS3TextFieldWidget, Select2Widget
from sqlalchemy import or_
from wtforms import SelectField, StringField
from wtforms.ext.sqlalchemy.fields import QuerySelectField
from wtforms.validators import DataRequired, Length, Regexp

from myapp import app, appbuilder, db, security_manager
from myapp.exceptions import MyappException
from myapp.forms import MyBS3TextAreaFieldWidget, MySelect2Widget
from myapp.models.model_model_define import Model_Define, MODEL_DEFINE_WORKFLOWS
from myapp.utils.model_define_onnx import (
    build_onnx_model,
    export_onnx_bytes,
    output_shape,
    template_list_for_engine,
    validate_dag,
)
from myapp.views.view_team import filter_join_org_project
from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

conf = app.config

DEFAULT_EXPORT_DIR = '/data/k8s/kubeflow/global/model_define'
NAME_PATTERN = r'^[a-z][a-z0-9\-_]*$'
NAME_REGEX = Regexp(NAME_PATTERN)


def validate_model_define_name(name):
    import re
    name = (name or '').strip()
    if not re.match(NAME_PATTERN, name) or len(name) > 100:
        raise MyappException('模型定义名称必须为英文名（小写字母开头，仅含小写字母/数字/-/_，最长 100 字符）')
    return name


def validate_model_define(item, exclude_id=None):
    """名称英文格式、唯一性、引擎合法性（8 选 1）、项目组必填。"""
    item.name = validate_model_define_name(item.name)
    if item.workflow not in MODEL_DEFINE_WORKFLOWS:
        raise MyappException('网络模型引擎必须为 %s 之一' % '/'.join(MODEL_DEFINE_WORKFLOWS))
    if not item.project_id:
        raise MyappException('模型定义必须关联项目组')
    query = db.session.query(Model_Define).filter(Model_Define.name == item.name)
    if exclude_id is not None:
        query = query.filter(Model_Define.id != exclude_id)
    if query.first():
        raise MyappException('模型定义名称「%s」已存在，请换名' % item.name)
    for field, label in (('dag_json', 'dag_json'), ('config', 'config'), ('expand', 'expand')):
        value = getattr(item, field)
        if value in (None, ''):
            setattr(item, field, '{}')
            continue
        try:
            json.loads(value)
        except (TypeError, ValueError) as e:
            raise MyappException('%s 不是合法 JSON: %s' % (label, e))
    return item


class Model_Define_Filter(MyappFilter):
    """非管理员仅可见已加入项目组的模型定义。"""

    def apply(self, query, func):
        if g.user.is_admin():
            return query
        join_projects_id = security_manager.get_join_projects_id(db.session)
        return query.filter(or_(self.model.project_id.in_(join_projects_id)))


def _check_edit_permission(model_define):
    if g.user.is_admin():
        return True
    if g.user and getattr(g.user, 'username', '') and model_define.created_by is not None:
        if g.user.username == model_define.created_by.username:
            return True
    return False


class Model_Define_ModelView_Base():
    label_title = _('模型定义')
    datamodel = SQLAInterface(Model_Define)
    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_order = ('changed_on', 'desc')
    order_columns = ['id']
    list_columns = ['id', 'project', 'model_define_url', 'workflow', 'creator', 'modified']
    show_columns = ['id', 'project', 'name', 'describe', 'workflow', 'dag_json', 'config', 'expand',
                    'created_by', 'changed_by', 'created_on', 'changed_on']
    add_columns = ['project', 'name', 'describe', 'workflow', 'dag_json', 'config']
    edit_columns = add_columns
    search_columns = ['name', 'describe', 'workflow']
    base_filters = [['id', Model_Define_Filter, lambda: []]]
    cols_width = {
        'project': {'type': 'ellip2', 'width': 150},
        'model_define_url': {'type': 'ellip2', 'width': 300},
        'workflow': {'type': 'ellip2', 'width': 120},
        'creator': {'type': 'ellip2', 'width': 100},
        'modified': {'type': 'ellip2', 'width': 120},
    }
    label_columns = {
        'project': _('项目组'),
        'name': _('名称'),
        'describe': _('描述'),
        'workflow': _('网络模型引擎'),
        'dag_json': _('网络结构 DAG'),
        'config': _('全局配置'),
        'model_define_url': _('编排入口'),
        'creator': _('创建者'),
        'modified': _('修改时间'),
    }
    add_form_extra_fields = {
        'name': StringField(
            _('名称'),
            description=_('英文名（小写字母开头，仅含小写字母/数字/-/_），唯一'),
            default='',
            widget=BS3TextFieldWidget(),
            validators=[DataRequired(), Length(1, 100), NAME_REGEX],
        ),
        'project': QuerySelectField(
            _('项目组'),
            query_factory=filter_join_org_project,
            allow_blank=False,
            widget=Select2Widget(),
        ),
        'describe': StringField(
            _('描述'),
            default='',
            widget=BS3TextFieldWidget(),
            description=_('模型描述'),
        ),
        'workflow': SelectField(
            _('网络模型引擎'),
            widget=MySelect2Widget(),
            default='CNN',
            description=_('选择网络模型引擎（8 种）'),
            choices=[[w, w] for w in MODEL_DEFINE_WORKFLOWS],
            validators=[DataRequired()],
        ),
        'dag_json': StringField(
            _('网络结构 DAG'),
            default='{}',
            widget=MyBS3TextAreaFieldWidget(rows=8),
            description=_('画布编排的层与上下游关系（JSON）'),
        ),
        'config': StringField(
            _('全局配置'),
            default='{}',
            widget=MyBS3TextAreaFieldWidget(rows=6),
            description=_('输入形状/opset 等全局配置（JSON）'),
        ),
    }
    edit_form_extra_fields = add_form_extra_fields

    def pre_add(self, item):
        validate_model_define(item)

    def pre_update(self, item):
        validate_model_define(item, exclude_id=item.id)

    def pre_add_web(self):
        self.default_filter = {'created_by': g.user.id}

    # 获取模型定义配置（画布加载/保存），结构与 ETL pipeline config 一致（visionPlus 编辑器通用）
    @expose_api(description="获取/保存模型定义配置（dag_json + config）", url="/config/<model_define_id>",
                methods=("GET", "POST"))
    def model_define_config(self, model_define_id):
        model_define = db.session.query(Model_Define).filter_by(id=model_define_id).first()
        if not model_define:
            return jsonify({'status': 1, 'message': __('模型定义不存在'), 'result': {}})
        if request.method.lower() == 'post':
            if not _check_edit_permission(model_define):
                return jsonify({'status': -1, 'message': __('只有创建者或管理员可修改'), 'result': {}})
            req_data = request.get_json(silent=True) or {}
            if 'config' in req_data:
                if not isinstance(req_data['config'], (dict, list)):
                    return jsonify({'status': 1, 'message': __('config 必须为对象'), 'result': {}})
                model_define.config = json.dumps(req_data['config'], indent=4, ensure_ascii=False)
            if 'dag_json' in req_data:
                if not isinstance(req_data['dag_json'], dict):
                    return jsonify({'status': 1, 'message': __('dag_json 必须为对象'), 'result': {}})
                model_define.dag_json = json.dumps(req_data['dag_json'], indent=4, ensure_ascii=False)
            db.session.commit()
        try:
            dag_json = json.loads(model_define.dag_json) if model_define.dag_json else {}
        except ValueError:
            # 存量脏数据直接暴露（不静默回空结构）
            raise MyappException('模型定义 dag_json 不是合法 JSON（id=%s）' % model_define.id)
        try:
            config_value = json.loads(model_define.config) if model_define.config else {}
        except ValueError:
            raise MyappException('模型定义 config 不是合法 JSON（id=%s）' % model_define.id)
        return jsonify({
            'id': model_define.id,
            'name': model_define.name,
            'label': model_define.describe or model_define.name,
            'project': model_define.project.describe if model_define.project else '',
            'workflow': model_define.workflow,
            'pipeline_ui_config': self._ui_config(),
            'pipeline_jump_button': [],
            'pipeline_run_button': [{
                'name': __('生成模型代码'),
                'action_url': '/model_define_modelview/api/submit_model_define/%s?format=json' % model_define.id,
            }],
            'dag_json': dag_json,
            'config': config_value,
            'message': 'success',
            'status': 0,
        })

    @staticmethod
    def _ui_config():
        return {
            'task_metadata_ui_config': {
                'metadata': {
                    'label': {
                        'type': 'str', 'label': __('中文名称'), 'require': 0, 'choice': [], 'range': '',
                        'default': '', 'placeholder': '', 'describe': __('层节点中文别名'), 'editable': 1,
                        'addable': 1,
                    },
                },
            },
            'templte_common_ui_config': {
                __('任务元数据'): {
                    'label': {
                        'type': 'str', 'item_type': 'str', 'label': __('中文名称'), 'require': 0, 'choice': [],
                        'range': '', 'default': '', 'placeholder': '', 'describe': __('层节点中文别名'),
                        'editable': 1, 'addable': 0,
                    },
                },
            },
        }

    @expose_api(description="模型定义层模板列表（默认 CNN）", url="/template/list/", methods=("GET",))
    @expose_api(description="指定模型定义的层模板列表（按其网络模型引擎）", url="/template/list/<model_define_id>",
                methods=("GET",))
    def template_list(self, model_define_id=None):
        workflow = request.args.get('workflow', '')
        if model_define_id:
            model_define = db.session.query(Model_Define).filter_by(id=model_define_id).first()
            if not model_define:
                return jsonify({'status': 1, 'message': __('模型定义不存在'), 'result': {}})
            workflow = model_define.workflow
        workflow = workflow or 'CNN'
        all_template = template_list_for_engine(workflow)
        index = 1
        for group in all_template['templte_list']:
            for template in all_template['templte_list'][group]:
                template['template_id'] = index
                template['changed_on'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                template['created_on'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                template['username'] = 'admin'
                index += 1
        return jsonify(all_template)

    @expose_api(description="提交模型定义：校验 DAG + ONNX 构建导出（?format=json 返回结果，否则 302 到模型定义页）",
                url="/submit_model_define/<model_define_id>", methods=["GET", "POST"])
    def submit_model_define(self, model_define_id):
        model_define = db.session.query(Model_Define).filter_by(id=model_define_id).first()
        if not model_define:
            raise MyappException('模型定义不存在: %s' % model_define_id)
        if not _check_edit_permission(model_define):
            return jsonify({'status': -1, 'message': __('只有创建者或管理员可提交'), 'result': {}})
        try:
            model, artifact_path, onnx_bytes = self._export_model_define(model_define)
        except ValueError as e:
            # 层 DAG/参数校验失败是业务错误（输入不合法），返回 status 1 给前端展示
            return jsonify({'status': 1, 'message': str(e), 'result': {}})
        result = {
            'model_define_id': model_define.id,
            'name': model_define.name,
            'workflow': model_define.workflow,
            'artifact_path': artifact_path,
            'onnx_bytes': len(onnx_bytes),
            'sha256': hashlib.sha256(onnx_bytes).hexdigest(),
            'output_shape': output_shape(model),
            'opset': model.opset_import[0].version,
        }
        if request.args.get('format') == 'json':
            return jsonify({'status': 0, 'message': 'success', 'result': result})
        return redirect('/frontend/modelDefine')

    def _export_model_define(self, model_define):
        dag_json = json.loads(model_define.dag_json) if model_define.dag_json else {}
        config = json.loads(model_define.config) if model_define.config else {}
        validate_dag(dag_json)
        model = build_onnx_model(model_define.workflow, dag_json, config)
        onnx_bytes = model.SerializeToString()
        export_dir = conf.get('MODEL_DEFINE_EXPORT_DIR', DEFAULT_EXPORT_DIR)
        target_dir = os.path.join(export_dir, model_define.name)
        os.makedirs(target_dir, exist_ok=True)
        artifact_path = os.path.join(target_dir, 'model.onnx')
        with open(artifact_path, 'wb') as f:
            f.write(onnx_bytes)
        try:
            expand = json.loads(model_define.expand) if model_define.expand else {}
        except ValueError:
            raise MyappException('模型定义 expand 不是合法 JSON（id=%s）' % model_define.id)
        expand['export'] = {
            'artifact_path': artifact_path,
            'onnx_bytes': len(onnx_bytes),
            'sha256': hashlib.sha256(onnx_bytes).hexdigest(),
            'output_shape': output_shape(model),
            'exported_on': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        }
        model_define.expand = json.dumps(expand, indent=4, ensure_ascii=False)
        db.session.commit()
        return model, artifact_path, onnx_bytes

    @expose_api(description="模型定义画布编排界面（重定向 visionPlus，scenes=model_define）", url="/web/<model_define_id>",
                methods=["GET"])
    def web(self, model_define_id):
        model_define = db.session.query(Model_Define).filter_by(id=model_define_id).first()
        if not model_define:
            raise MyappException('模型定义不存在: %s' % model_define_id)
        url = '/static/appbuilder/visonPlus/index.html?scenes=model_define&&pipeline_id=%s' % model_define_id
        return redirect('/frontend/showOutLink?url=%s' % urllib.parse.quote(url, safe=''))


class Model_Define_ModelView_Api(Model_Define_ModelView_Base, MyappModelRestApi):
    datamodel = SQLAInterface(Model_Define)
    route_base = '/model_define_modelview/api'


appbuilder.add_api(Model_Define_ModelView_Api)
