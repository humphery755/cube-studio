from flask_appbuilder.actions import action
from flask_babel import lazy_gettext as _
from sqlalchemy import or_

from myapp import appbuilder
from myapp.exceptions import MyappException
from myapp.models.model_job import Pipeline

from .base import MyappFilter
from .view_pipeline import Pipeline_ModelView_Api

# G3-4 固化任务流（04-管理.md G3-4，DOC-19）：管理员发布的「只可运行不可改」标准流水线。
# 与 demo 机制同族（复用 demo:true 先例）——标记存 parameter.immutable=true，
# 运行/复制直接继承基类端点（copy_db 复制时重置 parameter，副本天然可编辑）。
# 本视图只提供列表+运行+复制入口；新增/编辑/删除在本视图显式拒绝。


class Immutable_Filter(MyappFilter):
    """只出固化任务流：parameter 含 immutable:true（兼容 indent 与紧凑两种 JSON 序列化）。"""

    def apply(self, query, func):
        return query.filter(or_(
            Pipeline.parameter.contains('"immutable": "true"'),
            Pipeline.parameter.contains('"immutable":"true"'),
        ))


class Pipeline_Immutable_ModelView_Api(Pipeline_ModelView_Api):
    route_base = '/pipeline_immutable_modelview/api'
    label_title = _('固化任务流')
    # 固化列表只读：无 add/edit/delete 能力声明（RBAC 开启时 FAB 层即拒绝）
    base_permissions = ['can_list', 'can_show']
    base_filters = [["id", Immutable_Filter, lambda: []]]
    list_columns = ['id', 'project', 'pipeline_url', 'creator', 'modified']
    show_columns = ['id', 'project', 'name', 'describe', 'schedule_type', 'cron_time',
                    'global_env', 'parallelism', 'priority', 'creator', 'created_on']

    # 显式拒绝写操作（不依赖 RBAC 开关）：固化模板的维护在任务流列表由 admin 进行
    def pre_add_req(self, *args, **kwargs):
        raise MyappException('固化任务流视图不提供新增，请在任务流列表创建后由管理员固化')

    def pre_update_req(self, *args, **kwargs):
        raise MyappException('固化任务流视图不提供编辑，请复制出可编辑副本后修改')

    def pre_delete(self, pipeline):
        raise MyappException('固化任务流视图不提供删除，请由管理员解除固化后在任务流列表删除')

    @action("muldelete", "删除", "固化任务流视图不提供删除", "fa-trash", single=False)
    def muldelete(self, items):
        raise MyappException('固化任务流视图不提供删除，请由管理员解除固化后在任务流列表删除')


appbuilder.add_api(Pipeline_Immutable_ModelView_Api)