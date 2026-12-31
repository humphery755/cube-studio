import re

import pysnooper
from flask import jsonify,request
from myapp.views.baseSQLA import MyappSQLAInterface as SQLAInterface
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
from wtforms import SelectField, StringField
from myapp import appbuilder, conf
from flask_appbuilder.fieldwidgets import Select2Widget, BS3TextFieldWidget, Select2ManyWidget
from flask_appbuilder.baseviews import expose_api
from wtforms.validators import DataRequired, Regexp
from werkzeug.security import generate_password_hash,check_password_hash
from flask import (
    flash,
    g
)
from .baseApi import (
    MyappModelRestApi
)
import json
from myapp.security import MyUser, MyRole, MyUserRemoteUserModelView_Base, validate_password_strength
from myapp import db,cache
from myapp.exceptions import MyappException



class User_ModelView_Base(MyUserRemoteUserModelView_Base):

    list_columns = ["username",'nickname', "active", "roles_html", 'org', 'department_id']
    cols_width = {
        "username": {"type": "ellip1", "width": 150},
        "nickname": {"type": "ellip1", "width": 100},
        "active": {"type": "ellip1", "width": 100},
        "roles_html": {"type": "ellip1", "width": 200},
        "org": {"type": "ellip2", "width": 400}
    }
    spec_label_columns = {
        "get_full_name": _("全名称"),
        "first_name": _("姓"),
        "last_name": _("名"),
        "username": _("用户名"),
        "password": _("密码"),
        "active": _("激活"),
        "email": _("邮箱"),
        "roles": _("角色"),
        "roles_html": _("角色"),
        "last_login": _("最近一次登录"),
        "login_count": _("登录次数"),
        "fail_login_count": _("登录失败次数"),
        "created_on": _("创建时间"),
        "created_by": _("创建者"),
        "changed_on": _("修改时间"),
        "changed_by": _("修改者"),
        "secret": _("秘钥"),
        "org": _("组织架构"),
        "department_id": _("部门")
    }

# G1-4 平台用户删除保护：在跑 notebook/task/service 归属拒绝；否则历史数据 created_by 置空保留、级联删 project_user 行。
_TERMINAL_TASK_STATUS = {'succeeded', 'failed', 'error', 'deleted', 'terminated', 'success', 'stopped', 'unknown', ''}


def _user_running_resources(user_id):
    """返回该用户拥有的在跑资源标签列表（DB 层判定，不依赖 k8s）。"""
    import json
    from myapp.models.model_notebook import Notebook
    from myapp.models.model_job import Task
    from myapp.models.model_serving import InferenceService, Service
    running = []
    # Task：status 列非终态视为在跑/待调度
    for t in db.session.query(Task).filter_by(created_by_fk=user_id).all():
        st = (t.status or '').strip().lower()
        if st not in _TERMINAL_TASK_STATUS:
            running.append('task:%s' % t.id)
    # Notebook：expand.status 默认为 online（在跑）
    for n in db.session.query(Notebook).filter_by(created_by_fk=user_id).all():
        st = json.loads(n.expand).get('status', 'online') if n.expand else 'online'
        if st == 'online':
            running.append('notebook:%s' % n.id)
    # InferenceService：model_status == online
    for s in db.session.query(InferenceService).filter_by(created_by_fk=user_id).all():
        if (s.model_status or '') == 'online':
            running.append('inference:%s' % s.id)
    # Service：expand.status == online
    for s in db.session.query(Service).filter_by(created_by_fk=user_id).all():
        st = json.loads(s.expand).get('status', '') if s.expand else ''
        if st == 'online':
            running.append('service:%s' % s.id)
    return running


def _null_user_references(user_id):
    """删除用户前：把引用 ab_user 的通用 created_by/changed_by 外键列置空（历史保留，防 FK 阻断）。

    非空外键与归属表（project_user）直接删行；日志/收藏/用户属性这类历史归属置空保留。
    """
    from myapp.models.model_team import Project_User
    db.session.query(Project_User).filter_by(user_id=user_id).delete(synchronize_session=False)
    # 遍历所有表的 ab_user 外键列：可空的置空，不可空的删行
    for table in db.metadata.tables.values():
        for col in table.columns:
            for fk in col.foreign_keys:
                if fk.column.table.name == 'ab_user':
                    if col.nullable:
                        db.session.execute(
                            table.update().where(col == user_id).values({col: None})
                        )
                    else:
                        # 非空外键：仅 project_user 这类归属表，删行
                        db.session.execute(table.delete().where(col == user_id))


# 添加api
class User_ModelView_Api(User_ModelView_Base, MyappModelRestApi):
    datamodel = SQLAInterface(MyUser)
    route_base = '/users/api'
    base_permissions = ['can_list', 'can_edit', 'can_add', 'can_show', 'can_delete']

    # G1-4：删除前校验——在跑资源归属拒绝；否则置空历史 created_by、级联删 project_user
    def pre_delete(self, user):
        running = _user_running_resources(user.id)
        if running:
            raise MyappException('用户当前存在在跑资源(%s)，请先停止/清理后再删除' % (','.join(running)))
        _null_user_references(user.id)


appbuilder.add_api(User_ModelView_Api)


# 添加api
class UserInfo_ModelView_Api(User_ModelView_Base, MyappModelRestApi):
    datamodel = SQLAInterface(MyUser)
    route_base = '/userinfo/api'
    label_title = _('用户信息')
    base_permissions = []

    edit_columns = ['nickname','password', "email", 'org']
    show_columns = ["username",'nickname','email','org', "roles",'secret']

    # 打开标注平台获取的用户项目组
    @expose_api(description="个人信息",url="/current/userinfo", methods=["GET","POST"])
    def current_userinfo(self):
        if request.method == "GET":
            return jsonify({
                "username": g.user.username,
                "email": g.user.email,
                "nickname": g.user.nickname,
                "roles": ','.join([role.name for role in g.user.roles]),
                "active": g.user.active,
                "org": g.user.org,
                "secret": g.user.secret,
                "created_on": g.user.created_on,
                "changed_on": g.user.changed_on,
                "wechat": g.user.wechat
            })
        elif request.method == "POST":
            json_data = request.get_json(silent=True)
            user = db.session.query(MyUser).filter_by(id=g.user.id).first()
            user1 = db.session.query(MyUser).filter_by(username=user.username).first()
            user2 = db.session.query(MyUser).filter_by(email=user.email).first()
            if user1 and user1.id!=user.id or user2 and user2.id!=user.id:
                flash(_("用户名或邮箱已存在"))
                return self.response(400,**{"status": 1, "message": '用户名或邮箱已存在', "result": {}})
            user.username = json_data.get("username",user.username)
            new_password = json_data.get("password",user.password)
            if new_password and 'pbkdf2:sha256:' not in new_password:
                err = validate_password_strength(new_password)
                if err:
                    flash(_(err))
                    return self.response(422, **{"status": 1, "message": err, "result": {}})
                user.password = generate_password_hash(new_password)
            else:
                user.password = new_password if new_password else user.password

            user.org = json_data.get("org", user.org)
            user.email = json_data.get("email", user.email)
            user.nickname = json_data.get("nickname", user.nickname)
            user.wechat = json_data.get("wechat", user.wechat)
            db.session.commit()
            return self.response(200,**{"status": 0, "message": '修正完成', "result": {}})

appbuilder.add_api(UserInfo_ModelView_Api)
