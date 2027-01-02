from flask_appbuilder.baseviews import expose_api
from flask_appbuilder.fieldwidgets import Select2Widget
from flask_babel import lazy_gettext as _
from wtforms.ext.sqlalchemy.fields import QuerySelectField

from myapp import appbuilder, db
from myapp.exceptions import MyappException
from myapp.models.model_quota import Quota
from myapp.models.model_team import Project
from myapp.utils import resource_quota

from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

# R6 配额管理（L36-1 残留）：配额对象 CRUD + 当前在跑用量查看。
# 校验：至少关联项目组或用户；上限非负；同 scope（项目组+用户）唯一。

_QUOTA_LIMIT_FIELDS = (
    'max_task_cpu', 'max_task_mem', 'max_task_gpu',
    'max_parallel_cpu', 'max_parallel_mem', 'max_parallel_gpu',
    'max_history_cpu', 'max_history_mem', 'max_history_gpu',
)


def validate_quota(item, exclude_id=None):
    # REST 提交经 marshmallow load 后 project/user 是关系对象（外键列 flush 后才回填），统一取 id
    project_id = item.project_id if item.project_id is not None else getattr(item.project, 'id', None)
    user_id = item.user_id if item.user_id is not None else getattr(item.user, 'id', None)
    if project_id is None and user_id is None:
        raise MyappException('配额必须关联项目组或用户（至少一项）')
    for field in _QUOTA_LIMIT_FIELDS:
        if int(getattr(item, field) or 0) < 0:
            raise MyappException('%s 不能为负数' % field)
    query = db.session.query(Quota).filter_by(project_id=project_id, user_id=user_id)
    if exclude_id is not None:
        query = query.filter(Quota.id != exclude_id)
    if query.first():
        raise MyappException('该范围（项目组/用户）已存在配额配置，请直接修改现有配额')


def quota_usage(quota):
    """配额当前在跑用量（并行总和）+ 并行/单任务上限；k8s 不可达属于系统错误，上抛不静默。"""
    project = quota.project
    user = quota.user
    usage = resource_quota.sum_running_resources(
        username=user.username if user else None,
        org=project.org if project else None,
        project=project,
    )
    return {
        'quota_id': quota.id,
        'scope': quota.scope,
        'usage': usage,
        'limits': resource_quota.get_quota_limits(project=project, user=user),
        'task_limits': resource_quota.get_task_limits(project=project, user=user),
        'history_limits': resource_quota.get_history_limits(project=project, user=user),
    }


class Quota_ModelView(MyappModelRestApi):
    route_base = '/quota_modelview/api'
    label_title = _('配额管理')
    datamodel = SQLAInterface(Quota)

    base_permissions = ['can_add', 'can_show', 'can_edit', 'can_list', 'can_delete']
    base_order = ('id', 'desc')
    order_columns = ['id']
    list_columns = ['name', 'scope', 'max_task_cpu', 'max_task_mem', 'max_task_gpu',
                    'max_parallel_cpu', 'max_parallel_mem', 'max_parallel_gpu',
                    'max_history_cpu', 'max_history_mem', 'max_history_gpu', 'describe']
    show_columns = ['id', 'name', 'project', 'user', 'scope', 'max_task_cpu', 'max_task_mem', 'max_task_gpu',
                    'max_parallel_cpu', 'max_parallel_mem', 'max_parallel_gpu',
                    'max_history_cpu', 'max_history_mem', 'max_history_gpu', 'describe', 'created_on']
    add_columns = ['name', 'project', 'user', 'max_task_cpu', 'max_task_mem', 'max_task_gpu',
                   'max_parallel_cpu', 'max_parallel_mem', 'max_parallel_gpu',
                   'max_history_cpu', 'max_history_mem', 'max_history_gpu', 'describe']
    edit_columns = add_columns
    search_columns = ['name']
    label_columns = {
        'name': _('配额名称'),
        'project': _('项目组'),
        'user': _('用户'),
        'scope': _('范围'),
        'max_task_cpu': _('单任务 CPU 上限'),
        'max_task_mem': _('单任务内存上限(G)'),
        'max_task_gpu': _('单任务 GPU 上限'),
        'max_parallel_cpu': _('并行 CPU 总和上限'),
        'max_parallel_mem': _('并行内存总和上限(G)'),
        'max_parallel_gpu': _('并行 GPU 总和上限'),
        'max_history_cpu': _('历史 CPU 总和上限'),
        'max_history_mem': _('历史内存总和上限(G)'),
        'max_history_gpu': _('历史 GPU 总和上限'),
        'describe': _('描述'),
    }
    description_columns = {
        'project': _('项目组配额：作用于该项目组下的任务；留空=不限项目组'),
        'user': _('用户配额：同项目组下优先于项目组配额；留空=项目组级'),
        'max_task_cpu': _('单任务 CPU 上限（0=不限）；显式配置后超限的任务提交被拒绝'),
        'max_parallel_cpu': _('并行任务 CPU 总和上限（0=不限）；优先于项目组 expand 与 config 默认'),
        'max_history_cpu': _('历史任务 CPU 总和上限（0=不限）：本自然月累计 CPU 资源小时，经 OpenCost 统计'),
    }
    add_form_extra_fields = {
        'project': QuerySelectField(
            _('项目组'), allow_blank=True, widget=Select2Widget(),
            query_factory=lambda: db.session.query(Project).filter(Project.type == 'org'),
            description=_('项目组配额对象；留空表示不限项目组')),
        'user': QuerySelectField(
            _('用户'), allow_blank=True, widget=Select2Widget(),
            query_factory=lambda: db.session.query(appbuilder.sm.user_model),
            description=_('用户配额对象；留空表示项目组级配额')),
    }
    edit_form_extra_fields = add_form_extra_fields

    def pre_add(self, item):
        validate_quota(item)

    def pre_update(self, item):
        validate_quota(item, exclude_id=item.id)

    @expose_api(description="查看配额当前在跑用量与上限", url="/usage/<int:quota_id>", methods=["GET"])
    def usage(self, quota_id):
        quota = db.session.query(Quota).get(quota_id)
        if not quota:
            return {"status": 1, "message": "配额不存在", "result": {}}
        return {"status": 0, "message": "success", "result": quota_usage(quota)}


appbuilder.add_api(Quota_ModelView)
