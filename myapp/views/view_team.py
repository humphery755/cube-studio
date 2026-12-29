import re
import logging

from flask_appbuilder.baseviews import expose_api
from flask_appbuilder.fieldwidgets import BS3TextFieldWidget, Select2Widget, Select2ManyWidget
from myapp.views.baseSQLA import MyappSQLAInterface as SQLAInterface
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from myapp.models.model_team import Project, Project_User
from myapp.security import MyUser
from wtforms import SelectField, StringField
from myapp.utils import core
from myapp import appbuilder, conf
from markupsafe import Markup
from wtforms.ext.sqlalchemy.fields import QuerySelectField
from flask_appbuilder.fieldwidgets import Select2Widget, BS3TextFieldWidget
from myapp.exceptions import MyappException
from myapp import db, security_manager
from myapp.forms import MyBS3TextFieldWidget, MyBS3TextAreaFieldWidget, MySelect2Widget, MySelectMultipleField
from wtforms.validators import DataRequired, Regexp, Length, regexp
from flask import (
    flash,
    g, request
)
import pysnooper
from .base import MyappFilter
from .baseApi import (
    MyappModelRestApi
)
import json
from myapp.utils.py.py_k8s import K8s

from ..models.model_job import Repository


# 自己是创建者的才显示,id排序显示
class Creator_Filter(MyappFilter):
    # @pysnooper.snoop()
    def apply(self, query, func):
        if g.user.is_admin():
            return query.order_by(self.model.id.desc())

        return query.filter(self.model.created_by_fk == g.user.id).order_by(self.model.id.desc())

# 获取自己参加的某类project分组
class Project_Join_Filter(MyappFilter):
    # @pysnooper.snoop()
    def apply(self, query, value):
        if g.user.is_admin():
            return query.filter(self.model.type == value).order_by(self.model.id.desc())
        join_projects_id = security_manager.get_join_projects_id(db.session)
        return query.filter(self.model.id.in_(join_projects_id)).filter(self.model.type==value).order_by(self.model.id.desc())

# table show界面下的
class Project_User_ModelView_Base():
    label_title = _('组成员')
    datamodel = SQLAInterface(Project_User)
    add_columns = ['project', 'user', 'role', 'org']
    edit_columns = ['project','user', 'role', 'org']
    list_columns = ['user', 'role']

    add_form_query_rel_fields = {
        "project": [["name", Project_Join_Filter, 'org']]
    }
    add_form_extra_fields = {
        "project": QuerySelectField(
            _('项目组'),
            query_factory=lambda: db.session.query(Project),
            allow_blank=True,
            widget=Select2Widget(extra_classes="readonly"),
            description= _('只有creator可以添加修改组成员，可以添加多个creator')
        ),
        "role": SelectField(
            _('成员角色'),
            widget=Select2Widget(),
            default='dev',
            choices=[[x, x] for x in ['dev', 'ops', 'creator']],
            description= _('只有creator可以添加修改组成员，可以添加多个creator'),
            validators=[DataRequired()]
        ),
        # G1-4：组成员可用资源组暴露进表单，逗号分隔多个；消费点=该用户创建任务时资源组下拉过滤
        "org": StringField(
            _('可用资源组'),
            widget=BS3TextFieldWidget(),
            description= _('该成员在该项目组可用的资源组，多个用逗号分隔（对应机器 label org=xx）'),
            default='',
        )
    }
    edit_form_extra_fields = add_form_extra_fields


    # @pysnooper.snoop(watch_explode=('req_json'))
    def set_column(self, project_user):
        self.edit_form_extra_fields['user'] =  SelectField(
            _('用户'),
            description=_('英文名(小写字母、数字、-组成)，最长50个字符'),
            widget=MySelect2Widget(readonly=1),
            default=project_user.user.id,
            choices=[[project_user.user.id, project_user.user.username]],
            validators=[DataRequired()]
        )

    pre_update_web = set_column
    # pre_add_web = set_column

    def pre_add_req(self,req_json,*args,**kwargs):
        # 普通用户不能添加其他人进组
        if g.user and g.user.is_admin():
            return req_json
        creators = db.session().query(Project_User).filter_by(project_id=req_json.get('project')).filter_by(role='creator').all()
        creators = [creator.user.username for creator in creators]

        if g.user.username not in creators:
            raise MyappException('just creator can add/edit user')
    pre_update_req = pre_add_req

    # 校验是否有权限需改组内用户
    def check_edit_permission(self,item):
        if g.user.is_admin():
            return True
        creators = db.session().query(Project_User).filter_by(project_id=item.project_id).filter_by(role='creator').all()
        creators = [creator.user.username for creator in creators]
        if g.user.username in creators:
            return True
        return False

    check_delete_permission=check_edit_permission

    pre_update_req=pre_add_req



class Project_User_ModelView_Api(Project_User_ModelView_Base, MyappModelRestApi):
    datamodel = SQLAInterface(Project_User)
    route_base = '/project_user_modelview/api'

    def post_add(self, item):
        # Authentik 组同步：失败时回滚刚建的成员行（防「成员已加但组没同步」残留）
        try:
            _on_member_changed(item.project)
        except Exception:
            db.session.query(Project_User).filter(Project_User.id == item.id).delete()
            db.session.commit()
            raise

    def post_update(self, item):
        # 成员跨项目组移动（PUT 改 project）时旧组/新组都要对齐
        _on_member_changed(item.project)
        history = db.inspect(item).attrs.project_id.history
        for old_pid in history.deleted:
            if old_pid is not None and old_pid != item.project_id:
                old_project = db.session.query(Project).filter_by(id=old_pid).first()
                if old_project is not None:
                    _on_member_changed(old_project)

    def post_delete(self, item):
        # item 已删（detached），按 project_id 反查项目组再对齐
        project = db.session.query(Project).filter_by(id=item.project_id).first()
        if project is not None:
            _on_member_changed(project)


appbuilder.add_api(Project_User_ModelView_Api)


# 获取某类project分组
class Project_Filter(MyappFilter):
    # @pysnooper.snoop()
    def apply(self, query, value):
        return query.filter(self.model.type == value).order_by(self.model.id.desc())


# query joined project
# @pysnooper.snoop()
def filter_join_org_project():
    query = db.session.query(Project)
    if g.user.is_admin():
        return query.filter(Project.type == 'org').order_by(Project.id.desc())

    my_user_id = g.user.get_id() if g.user else 0
    owner_ids_query = db.session.query(Project_User.project_id).filter(Project_User.user_id == my_user_id)

    return query.filter(Project.id.in_(owner_ids_query)).filter(Project.type == 'org').order_by(Project.id.desc())


class Project_ModelView_Base():

    # @pysnooper.snoop()
    def pre_update(self, item):
        if self.pre_add:
            self.pre_add(item)

        if not item.type:
            item.type = self.project_type
        if item.expand:
            core.validate_json(item.expand)
            item.expand = json.dumps(json.loads(item.expand), indent=4, ensure_ascii=False)
        # Authentik 组同步：项目组改名时对齐组名（未配置跳过；同步失败上抛阻断更新）
        history = db.inspect(item).attrs.name.history
        old_name = history.deleted[0] if history.deleted else item.name
        _on_project_updated(item, old_name)

    def check_edit_permission(self,item):
        if not g.user.is_admin() and g.user.username not in item.get_creators():
            return False
        return True

    def check_delete_permission(self,item):
        if not g.user.is_admin():
            return False
        return True

    # @pysnooper.snoop()
    def post_list(self, items):
        return core.sort_expand_index(items)


class Project_ModelView_job_template_Api(Project_ModelView_Base, MyappModelRestApi):
    route_base = '/project_modelview/job_template/api'
    datamodel = SQLAInterface(Project)
    base_permissions = ['can_add', 'can_edit', 'can_delete', 'can_list', 'can_show']
    base_order = ('id', 'desc')
    order_columns = ['id']
    cols_width = {
        "name": {"type": "ellip1", "width": 100},
        "describe": {"type": "ellip1", "width": 150},
        "user": {"type": "ellip2", "width": 700},
        "job_template": {"type": "ellip2", "width": 700},
        "type": {"type": "ellip1", "width": 100},
    }
    add_columns = ['name', 'describe', 'expand']
    search_columns=["name"]
    edit_columns = add_columns

    project_type = 'job-template'
    base_filters = [["id", Project_Filter, project_type]]
    list_columns = ['name','job_template', 'type']
    label_title = _('模板分组')
    edit_form_extra_fields = {
        'type': StringField(
            _('模板分组'),
            description='',
            widget=MyBS3TextFieldWidget(value=project_type, readonly=1),
            default=project_type,
        ),
        'expand': StringField(
            _('扩展'),
            description= _('扩展参数。示例参数：<br>"index": 0   表示在pipeline编排中的模板列表的排序位置'),
            widget=MyBS3TextAreaFieldWidget(is_json=True),
            default='{}',
        )
    }
    add_form_extra_fields = edit_form_extra_fields

    def post_add(self, item):
        if not item.type:
            item.type = self.project_type
        db.session.commit()


    # 配置只有管理员可以添加和删除
    def add_more_info(self,response, **kwargs):
        if g.user.is_admin():
            response['permissions']=['can_add', 'can_edit', 'can_delete', 'can_list', 'can_show']
        else:
            response['permissions'] = ['can_list', 'can_show']

appbuilder.add_api(Project_ModelView_job_template_Api)


class Project_ModelView_org_Api(Project_ModelView_Base, MyappModelRestApi):
    route_base = '/project_modelview/org/api'
    datamodel = SQLAInterface(Project)
    base_permissions = ['can_add', 'can_edit', 'can_delete', 'can_list', 'can_show']
    base_order = ('id', 'desc')
    order_columns = ['id']
    cols_width = {
        "name": {"type": "ellip1", "width": 100},
        "describe": {"type": "ellip1", "width": 150},
        "user": {"type": "ellip2", "width": 700},
        "project_user":{"type": "ellip2", "width": 700},
        "type": {"type": "ellip1", "width": 100},
    }
    add_columns = ['name', 'describe', 'expand']
    search_columns=["name"]
    edit_columns = add_columns
    project_type = 'org'
    base_filters = [["id", Project_Filter, project_type]]
    spec_label_columns = {
        "cluster_name": _('集群'),
        "org":_("资源组")
    }
    list_columns = ['name', 'project_user','cluster_name','org']
    related_views = [Project_User_ModelView_Api, ]
    label_title = _('项目分组')
    edit_form_extra_fields = {
        'type': StringField(
            _('项目分组'),
            description='',
            widget=MyBS3TextFieldWidget(value=project_type, readonly=1),
            default=project_type,
        ),
        'expand': StringField(
            _('扩展'),
            description= _('扩展参数。示例参数：<br>"cluster": "dev"<br>"org": "public"<br>"volume_mount": "kubeflow-user-workspace(pvc):/mnt/;/data/k8s/../group1(hostpath):/group1"<br>"SERVICE_EXTERNAL_IP":"xx.内网.xx.xx|xx.公网.xx.xx"'),
            widget=MyBS3TextAreaFieldWidget(),
            default=json.dumps({"cluster": "dev", "org" : "public"}, indent=4, ensure_ascii=False),
        )
    }
    add_form_extra_fields = edit_form_extra_fields

    expand_columns = {
        "expand": {
            "cluster": SelectField(
                label= _('集群'),
                widget=Select2Widget(),
                default='dev',
                description= _('使用该项目组的所有任务部署到的目的集群'),
                choices=[[x, x] for x in list(conf.get('CLUSTERS', {"dev": {}}).keys())],
                validators=[DataRequired()]
            ),
            'volume_mount': StringField(
                label= _('挂载'),
                default='kubeflow-user-workspace(pvc):/mnt/',
                description= _('<span style="word-break: break-all;">使用该项目组新增的所有pod会自动添加该挂载，格式:<br>$pvc_name1(pvc):/$container_path1,$hostpath1(hostpath):/$container_path2,$storage_name(storage):/$container_path3 <br>注意pvc会自动挂载对应目录下的个人username子目录。示例：<br>kubeflow-user-workspace(pvc):/mnt/,/data/k8s/kubeflow/group1(hostpath):/group1</span>'),
                widget=BS3TextFieldWidget(),
                validators=[Regexp('^[\x00-\x7F]*$')]
            ),
            'SERVICE_EXTERNAL_IP': StringField(
                label = _('服务代理ip'),
                default='',
                description = _("服务的代理ip，xx.内网.xx.xx|xx.公网.xx.xx"),
                widget=BS3TextFieldWidget()
            ),
            "org": SelectField(
                label = _('资源组'),
                widget = MySelect2Widget(can_input=True),
                default='public',
                choices=[[x, x] for x in ['public']],
                description = _('使用该项目组的所有任务部署到的目的资源组，通过机器label org=xx决定；多个用逗号分隔（如 public,gpu，调度拼 org in (...)）'),
                validators=[DataRequired()]
            ),
            "node_selector": StringField(
                label = _('机器选择'),
                default='',
                description = _('使用该项目组的所有任务/notebook默认部署的机器标签（多选，分号分隔，如 notebook=true;region=bj），数据源见「机器管理」页节点 label（/node/api/list）；填写即附加约束，与任务自身机器选择取交集'),
                widget=BS3TextFieldWidget()
            )
        }
    }

    # 项目组不再支持指定命名空间，统一使用全局命名空间配置。
    def get_project_namespaces(self):
        return {
            "NOTEBOOK_NAMESPACE": conf.get('NOTEBOOK_NAMESPACE', 'jupyter'),
            "PIPELINE_NAMESPACE": conf.get('PIPELINE_NAMESPACE', 'pipeline'),
            "SERVICE_NAMESPACE": conf.get('SERVICE_NAMESPACE', 'service'),
            "AUTOML_NAMESPACE": conf.get('AUTOML_NAMESPACE', 'automl'),
        }

    # @pysnooper.snoop(watch_explode=('req_json'))
    def pre_add_req(self, req_json, *args, **kwargs):

        volumns = req_json.get('volume_mount', '') or ''
        cluster = req_json.get('cluster', conf.get('ENVIRONMENT', ''))
        config_path = conf.get('CLUSTERS', {}).get(cluster, {}).get('KUBECONFIG', '')
        k8s_client = K8s(config_path)

        volumns = [x.strip().replace(' ', '') for x in re.split(',|;', volumns.replace('，',','))]
        new_volumns = []
        for index, volumn in enumerate(volumns):
            if '(pvc)' in volumn or '(pvc-share)' in volumn:
                pvc_name = volumn.split(':')[0].strip().replace('(pvc)', '').replace('(pvc-share)','').strip()
                for namespace in list(set(self.get_project_namespaces().values())):
                    pvc = k8s_client.get_pvc(name=pvc_name, namespace=namespace)
                    if not pvc:
                        raise Exception(f'pvc {pvc_name} not exist in {namespace} namespace')
            if volumn.strip() and '(pvc)' not in volumn and '(pvc-share)' not in volumn and '(hostpath)' not in volumn and '(storage)' not in volumn and '(configmap)' not in volumn and '(memory)' not in volumn:
                if ':' in volumn and '(' not in volumn:
                    volumn = volumn.split(':')[0] + "(hostpath):" + volumn.split(':')[1]
                else:
                    raise Exception(f'find invalid volumn config {volumn}, must belong (pvc)(pvc-share)(hostpath)(storage)(configmap)(memory)')
            new_volumns.append(volumn)
        # 做一些书写修正
        volumns = ';'.join(new_volumns)
        req_json['volume_mount']=volumns
        return req_json

    pre_update_req = pre_add_req

    # add project user
    def post_add(self, item):
        if not item.type:
            item.type = self.project_type
        creator = Project_User(role='creator', user=g.user, project=item)
        db.session.add(creator)
        db.session.commit()
        # Authentik 组同步：失败时回滚刚建的项目组行（防「已建但组没同步」的假成功残留，重试不再撞唯一约束）
        try:
            _on_project_added(item)
        except Exception:
            db.session.query(Project_User).filter(Project_User.project_id == item.id).delete()
            db.session.query(Project).filter(Project.id == item.id).delete()
            db.session.commit()
            raise

    def pre_delete(self, item):
        # Authentik 组同步：删除项目组前删对应组（失败上抛阻断删除；组先删、DB 后删的不一致
        # 由 sync-authentik-groups 全量命令幂等重建兜底）
        _on_project_deleted(item)


    # @pysnooper.snoop(watch_explode=('response',))
    def add_more_info(self, response, **kwargs):
        if g.user.is_admin():
            response['permissions']=['can_add', 'can_edit', 'can_delete', 'can_list', 'can_show']
        else:
            response['permissions'] = ['can_list', 'can_show']

appbuilder.add_api(Project_ModelView_org_Api)

class Project_ModelView_Api(Project_ModelView_Base, MyappModelRestApi):
    datamodel = SQLAInterface(Project)
    route_base = '/project_modelview/api'
    related_views = [Project_User_ModelView_Api, ]




appbuilder.add_api(Project_ModelView_Api)


# ------------------------------------------------------------
# Authentik 组同步（环境受限档：真实 Authentik 部署就绪后联调）。
# 项目组/成员 CRUD → Authentik 组 cube-<项目组名> 幂等对齐；
# 未配置 AUTHENTIK_* 时 WARN 跳过（不阻塞业务）；同步失败显式上抛（铁律 8）。
# ------------------------------------------------------------
def _sync_authentik_group(project):
    from myapp.utils import authentik_sync
    client = authentik_sync.get_client()
    if client is None:
        logging.getLogger(__name__).warning(
            '未配置 AUTHENTIK_BASE_URL/AUTHENTIK_API_TOKEN，跳过项目组「%s」的组同步', project.name)
        return
    emails = [u.email for u in db.session.query(MyUser)
              .join(Project_User, Project_User.user_id == MyUser.id)
              .filter(Project_User.project_id == project.id).all() if u.email]
    client.sync_group(project.id, project.name, emails)


def _on_project_added(project):
    _sync_authentik_group(project)


def _on_project_updated(project, old_name):
    # 仅项目组（org）改名触发同步——模板分组/其它 Project 类型与标注可见性无关
    if project.type == 'org' and project.name != old_name:
        _sync_authentik_group(project)


def _on_project_deleted(project):
    from myapp.utils import authentik_sync
    client = authentik_sync.get_client()
    if client is None:
        logging.getLogger(__name__).warning(
            '未配置 AUTHENTIK_BASE_URL/AUTHENTIK_API_TOKEN，跳过项目组「%s」的组删除', project.name)
        return
    client.delete_group(project.name)


def _on_member_changed(project):
    _sync_authentik_group(project)
