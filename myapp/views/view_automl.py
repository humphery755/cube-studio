"""自动学习（AutoML）视图：/automl_modelview/api。

平台侧只做胶水：场景模板查询、训练数据上传、提交「训练 → 部署」流水线、训练结果展示。
训练/调参/选模由 FLAML 算子（job-template/job/automl）完成。
"""
from flask import g, jsonify, request
from flask_appbuilder.baseviews import expose_api
from flask_appbuilder.fieldwidgets import Select2Widget
from flask_babel import lazy_gettext as _
from wtforms import SelectField

from myapp import appbuilder, db
from myapp.models.model_automl import Automl
from myapp.utils import automl, dataset_files

from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface


def _scene_choices():
    return [[item['value'], item['label']] for item in automl.scene_list()]


class Automl_ModelView_Api(MyappModelRestApi):
    route_base = '/automl_modelview/api'
    label_title = _('自动学习')
    datamodel = SQLAInterface(Automl)

    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['id', 'name', 'label', 'scene', 'project_id', 'status', 'pipeline_id', 'created_on']
    show_columns = ['id', 'name', 'label', 'describe', 'scene', 'project_id', 'user_id', 'dataset_path',
                    'label_column', 'time_budget', 'metric', 'status', 'pipeline_id', 'model_path',
                    'metrics', 'expand', 'created_on', 'changed_on']
    add_columns = ['name', 'label', 'describe', 'scene', 'project_id', 'label_column', 'time_budget', 'metric']
    edit_columns = add_columns
    search_columns = ['name', 'label', 'scene', 'status']
    label_columns = {
        'name': _('英文名'),
        'label': _('中文名'),
        'describe': _('描述'),
        'scene': _('场景'),
        'project_id': _('项目组'),
        'dataset_path': _('训练数据'),
        'label_column': _('标签列'),
        'time_budget': _('搜索时间预算(秒)'),
        'metric': _('优化指标'),
        'status': _('状态'),
        'pipeline_id': _('训练流水线'),
        'model_path': _('模型目录'),
        'metrics': _('结果指标'),
    }

    def pre_add_web(self, item=None):
        self.add_form_extra_fields['scene'] = SelectField(
            _('场景'), widget=Select2Widget(), choices=_scene_choices())

    pre_update_web = pre_add_web

    def _validate(self, item):
        automl.validate_name(item.name)
        if not (item.name or '').strip():
            raise ValueError('英文名不能为空')
        automl.get_scene(item.scene)
        if item.time_budget is not None and int(item.time_budget) <= 0:
            raise ValueError('搜索时间预算必须大于 0')

    def pre_add(self, item):
        self._validate(item)
        item.user_id = g.user.id if g.user and getattr(g.user, 'id', None) else item.user_id
        item.status = item.status or 'created'
        item.expand = item.expand or '{}'

    def pre_update(self, item):
        self._validate(item)

    def _get_record(self, automl_id):
        return db.session.query(Automl).filter_by(id=automl_id).first()

    def _can_edit(self, record):
        if g.user and g.user.is_admin():
            return True
        return bool(g.user and record.user_id == g.user.id)

    @expose_api(description='自动学习场景列表', url='/scenes', methods=['GET'])
    def scenes(self):
        return jsonify({'status': 0, 'message': 'success', 'result': automl.scene_list()})

    @expose_api(description='上传训练数据（CSV/TSV）', url='/upload_data/<int:automl_id>', methods=['POST'])
    def upload_data(self, automl_id):
        record = self._get_record(automl_id)
        if not record:
            return jsonify({'status': 1, 'message': '自动学习记录不存在', 'result': {}}), 404
        if not self._can_edit(record):
            return jsonify({'status': 1, 'message': '无权限操作该自动学习任务', 'result': {}}), 403
        try:
            virtual = automl.upload_data(record, request.files.get('file'))
        except (ValueError, dataset_files.DatasetFileError) as e:
            return jsonify({'status': 1, 'message': str(e), 'result': {}}), 400
        except dataset_files.DatasetFileTooLarge as e:
            return jsonify({'status': 1, 'message': str(e), 'result': {}}), 413
        return jsonify({'status': 0, 'message': 'success', 'result': {'dataset_path': virtual}})

    @expose_api(description='提交自动学习训练（训练 → 部署流水线）', url='/train/<int:automl_id>',
                methods=['GET', 'POST'])
    def train(self, automl_id):
        record = self._get_record(automl_id)
        if not record:
            return jsonify({'status': 1, 'message': '自动学习记录不存在', 'result': {}}), 404
        if not self._can_edit(record):
            return jsonify({'status': 1, 'message': '无权限操作该自动学习任务', 'result': {}}), 403
        try:
            pipeline = automl.create_pipeline(record, g.user)
        except PermissionError as e:
            return jsonify({'status': 1, 'message': str(e), 'result': {}}), 403
        except ValueError as e:
            return jsonify({'status': 1, 'message': str(e), 'result': {}}), 400
        except RuntimeError as e:
            return jsonify({'status': 1, 'message': str(e), 'result': {}}), 500
        return jsonify({
            'status': 0, 'message': 'success',
            'result': {
                'pipeline_id': pipeline.id,
                'redirect_url': '/pipeline_modelview/api/web/%s' % pipeline.id,
            },
        })

    @expose_api(description='自动学习训练结果', url='/result/<int:automl_id>', methods=['GET'])
    def result(self, automl_id):
        record = self._get_record(automl_id)
        if not record:
            return jsonify({'status': 1, 'message': '自动学习记录不存在', 'result': {}}), 404
        out = {
            'status': automl.pipeline_status(record),
            'pipeline_id': record.pipeline_id,
            'model_path': record.model_path,
            'metrics': None,
        }
        try:
            out['metrics'] = automl.read_metrics(record)
        except FileNotFoundError as e:
            # 业务状态：训练流水线尚未产出结果（非系统错误）
            out['message'] = str(e)
        return jsonify({'status': 0, 'message': 'success', 'result': out})


appbuilder.add_api(Automl_ModelView_Api)
