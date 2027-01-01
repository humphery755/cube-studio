import re
import math
from datetime import datetime

from flask_login import current_user
import logging
import jwt
from flask_jwt_extended import current_user as current_user_jwt
import pysnooper
from flask import current_app
from flask_appbuilder.security.sqla.manager import SecurityManager
from flask_babel import lazy_gettext as _
from flask_appbuilder.security.views import (
    RoleModelView,
    UserModelView
)
from markupsafe import Markup
from werkzeug.security import generate_password_hash, check_password_hash

from flask_appbuilder.models.sqla.interface import SQLAInterface
from flask_appbuilder.widgets import ListWidget

from flask_appbuilder.security.views import expose

from flask import g, flash, request, session
from sqlalchemy import (
    Boolean,
    Text
)
from flask_appbuilder.const import (
    AUTH_DB,
    AUTH_LDAP,
    AUTH_OAUTH,
    AUTH_REMOTE_USER,
    AUTH_OID,
    LOGMSG_WAR_SEC_LOGIN_FAILED
)
from flask_appbuilder.security.views import SimpleFormView
from wtforms import SelectField, StringField
from wtforms.validators import (
    DataRequired, Regexp, Length, ValidationError
)

from flask_appbuilder.fieldwidgets import BS3TextFieldWidget, Select2Widget
from flask_appbuilder.forms import DynamicForm

# G1-2 密码策略与登录锁定参数（默认值，可经 config 覆盖）
PASSWORD_MIN_LENGTH = 8
PASSWORD_MIN_CLASSES = 2
LOGIN_LOCK_THRESHOLD = 5          # 连续失败 N 次
LOGIN_LOCK_SECONDS = 30 * 60      # 锁定 T 秒（30 分钟）

_CHAR_CLASSES = [
    re.compile(r'[a-z]'),   # 小写
    re.compile(r'[A-Z]'),   # 大写
    re.compile(r'\d'),      # 数字
    re.compile(r'[^A-Za-z0-9]'),  # 特殊字符
]


def validate_password_strength(password):
    """校验密码强度：至少 PASSWORD_MIN_LENGTH 位且包含至少两类字符。
    返回错误文案（'' 表示通过）。NIST SP 800-63B：长度优先于复杂度。
    """
    if password is None:
        return '密码不能为空'
    if len(password) < PASSWORD_MIN_LENGTH:
        return '密码长度不能少于%d位' % PASSWORD_MIN_LENGTH
    class_count = sum(1 for pattern in _CHAR_CLASSES if pattern.search(password))
    if class_count < PASSWORD_MIN_CLASSES:
        return '密码需包含大/小写字母、数字、特殊字符中至少两类'
    return ''


class PasswordStrength(object):
    """WTForms validator：接入 add/edit 表单的 password 字段。"""

    def __init__(self, message=None):
        self.message = message

    def __call__(self, form, field):
        err = validate_password_strength(field.data)
        if err:
            raise ValidationError(err)


# G1-2 登录锁定：连续失败 LOGIN_LOCK_THRESHOLD 次锁定 LOGIN_LOCK_SECONDS 秒，
# 消费 fail_login_count；锁定期在缓存中记截止时间戳（TTL 兜底自动过期）。
_LOGIN_LOCK_PREFIX = 'login_lock:'


def _login_lock_key(username):
    return _LOGIN_LOCK_PREFIX + str(username)


def is_login_locked(username):
    """锁定中返回剩余秒数（>0），否则返回 0。"""
    from myapp import cache
    if not username or not cache:
        return 0
    deadline = cache.get(_login_lock_key(username))
    if not deadline:
        return 0
    remaining = int(deadline) - int(datetime.now().timestamp())
    if remaining <= 0:
        unlock_login(username)  # 冷却期满自动解锁
        return 0
    return remaining


def lock_login(username):
    """记录锁定截止时间戳（TTL=LOGIN_LOCK_SECONDS 兜底过期）。"""
    from myapp import cache
    if not username or not cache:
        return
    deadline = int(datetime.now().timestamp()) + LOGIN_LOCK_SECONDS
    cache.set(_login_lock_key(username), deadline, timeout=LOGIN_LOCK_SECONDS)


def unlock_login(username):
    from myapp import cache
    if not username or not cache:
        return
    cache.delete(_login_lock_key(username))


def maybe_lock_after_fail(username, user):
    """登录失败后按 fail_login_count 判定是否触发锁定；触发返回剩余秒数，否则 None。"""
    fail_count = user.fail_login_count if user and user.fail_login_count else 0
    if fail_count >= LOGIN_LOCK_THRESHOLD:
        lock_login(username)
        return is_login_locked(username)
    return None


# expand user
from flask_appbuilder.security.sqla.models import User,Role
from sqlalchemy import Column, String,Integer,ForeignKey
from sqlalchemy.orm import backref, relationship
from sqlalchemy.ext.declarative import declared_attr

from myapp.models.base import MyappModelBase
class MyUser(User,MyappModelBase):
    __tablename__ = 'ab_user'
    nickname = Column(String(200))   # 昵称
    org = Column(String(200))   # Organization
    department_id = Column(Integer, ForeignKey('department.id'), nullable=True)   # R7 组织架构：所属部门
    quota = Column(String(2000))  # 资源配额
    active = Column(Boolean,default=True)
    balance = Column(Text(),default="{}")  # 余额，冻结余额，余额不足是否关机，真实还是虚拟余额
    wechat = Column(String(200))  # 微信
    phone = Column(String(200))  # 电话号码
    coupon = Column(Text(),default="{}")  # 优惠券：名称，使用条件，生效时间，失效时间，余额，原始面值，状态
    voucher = Column(Text(),default="{}")  # 代金券：名称，类型，规则，最高抵扣，面额，折扣，生效时间，失效时间，状态，适用产品，适用范围
    bill = Column(Text(),default="{}")  # 发票信息:发票抬头,发票类型,纳税人识别号,开户银行名称,基本开户账号,注册场所地址,注册固定电话,收件人姓名,手机号,地址,
    real_name_authentication = Column(Text(),default="{}")  # 实名认证：真实姓名，身份证；企业证件类型，企业证件附件，企业名称，企业证件号码，法人/被授权人身份(法定代表人，被授予人)，身份证件附件正面，身份证件背面，姓名，证件号码，状态
    subaccount = Column(Text(),default="{}")  # 子用户，用于表征子账户的信息：父账户，累计消息，共享主帐号余额，子账户权限

    def get_full_name(self):
        return self.username

    def __repr__(self):
        return self.username

    def is_admin(self):
        user_roles = [role.name.lower() for role in list(self.roles)]
        if "admin" in user_roles:
            return True
        return False

    def is_system(self):
        """系统管理员（多租户 L29-4）：跨租户可见；租户管理员 is_admin() 且非本方法。"""
        return self.username == 'admin' or self.org == 'system' or not self.org

    # 余额（计费族）：ab_user.balance 为 JSON 文本 {"balance": 0, "frozen": 0}，balance 为可用余额（元）
    def _balance_data(self):
        import json
        return json.loads(self.balance) if self.balance else {}

    def get_balance(self):
        return float(self._balance_data().get('balance', 0) or 0)

    def add_balance(self, amount, session=None):
        """余额入账（元），返回新余额；先锁用户行再读改写 JSON，避免并发入账丢更新。"""
        amount = round(float(amount), 2)
        if amount < 0:
            raise ValueError('入账金额不能为负：%s' % amount)
        return self._change_balance(amount, session)

    def deduct_balance(self, amount, session=None):
        """余额扣减（元），余额不足抛 ValueError（调用方据此走欠费处理），返回新余额。"""
        amount = round(float(amount), 2)
        if amount < 0:
            raise ValueError('扣减金额不能为负：%s' % amount)
        return self._change_balance(-amount, session)

    def _change_balance(self, delta, session=None):
        import json
        from myapp import db
        session = session or db.session
        locked = session.query(MyUser).filter(MyUser.id == self.id).with_for_update().first() or self
        data = json.loads(locked.balance) if locked.balance else {}
        current = float(data.get('balance', 0) or 0)
        new_value = round(current + delta, 2)
        if new_value < 0:
            raise ValueError('余额不足：当前余额 %s，需要 %s' % (current, -delta))
        data['balance'] = new_value
        locked.balance = json.dumps(data, ensure_ascii=False)
        if locked is not self:
            self.balance = locked.balance
        return new_value

    @property
    def secret(self):
        if self.changed_on:
            pass
            # help(self.changed_on)
            # timestamp = int(func.date_format(self.changed_on))
            timestamp = int(self.changed_on.timestamp())
            payload = {
                # "iss": "cube-studio",
                "sub":self.username
                # "iat": timestamp,  # Issue period
                # "nbf": timestamp,  # Effective Date
                # "exp": timestamp + 60 * 60 * 24 * 30 * 12,  # Valid for 12 months
            }

            from myapp import conf
            global_password = conf.get('JWT_PASSWORD','cube-studio')
            encoded_jwt = jwt.encode(payload, global_password, algorithm='HS256')
            # 去掉固定的 HS256 header，只保留 payload.signature，缩短 token 长度
            return encoded_jwt.split('.', 1)[1]
        return ''

    @property
    def roles_html(self):
        return "["+', '.join([role.name for role in self.roles]) +"]"

import pysnooper
class MyRole(Role,MyappModelBase):
    __tablename__ = 'ab_role'

    @property
    def permissions_html(self):
        return "["+'],\n['.join([permission.permission.name + " on "+permission.view_menu.name for permission in self.permissions]) +"]"

# customize role view
class MyRoleModelView(RoleModelView):

    datamodel = SQLAInterface(MyRole)
    order_columns = ["id"]
    base_order = ('id', 'desc')
    route_base = "/roles"
    list_columns = ["name", "permissions"]
    base_permissions = ['can_list', 'can_edit', 'can_add', 'can_show']


class MyUserRemoteUserModelView_Base():
    label_title = _('用户')
    datamodel = SQLAInterface(MyUser)

    base_permissions = ['can_list', 'can_edit', 'can_add', 'can_show']

    list_columns = ["username",'nickname', "active", "roles"]

    edit_columns = ["username",'nickname','password', "active", "email", "roles", 'org', 'department_id']
    add_columns = ["username",'nickname','password', "email", "roles", 'org', 'department_id']
    show_columns = ["username", 'nickname', "active",'email','org', "roles",'secret', 'department_id']
    describe_columns={
        "roles": "Admin角色拥有管理员权限，Gamma为普通用户角色"
    }

    label_columns = {
        "get_full_name": _("全名称"),
        "first_name": _("姓"),
        "last_name": _("名"),
        "username": _("用户名"),
        'nickname':_("昵称"),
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
    spec_label_columns = label_columns

    order_columns=['id']
    search_columns = ["username",'nickname', 'org']
    base_order = ('id', 'desc')
    # 个人查看详情额展示的信息
    user_show_fieldsets = [
        (
            _("用户信息"),
            {"fields": ["username",'nickname', "active", "roles", "email",'secret','org']},
        )
    ]
    show_fieldsets = user_show_fieldsets

    add_form_extra_fields = {
        "username" : StringField(
            _("用户名"),
            validators=[DataRequired(), Regexp("^[a-z][a-z0-9\-]*[a-z0-9]$")],
            widget=BS3TextFieldWidget(),
            description=_("用户名只能由小写字母、数字、-组成"),
        ),
        "nickname": StringField(
            _("昵称"),
            validators=[DataRequired()],
            widget=BS3TextFieldWidget(),
            description=_("中文名"),
        ),
        "password": StringField(
            _("密码"),
            validators=[DataRequired(), PasswordStrength()],
            widget=BS3TextFieldWidget(),
            description=_("密码长度不少于%d位，且包含大/小写字母、数字、特殊字符中至少两类" % PASSWORD_MIN_LENGTH),
        ),
        "email": StringField(
            _("邮箱"),
            validators=[DataRequired(), Regexp(".*@.*\..*")],
            widget=BS3TextFieldWidget()
        ),
        "org": StringField(
            _("组织架构"),
            widget=BS3TextFieldWidget(),
            description=_("组织架构，自行填写"),
        )
    }
    edit_form_extra_fields = add_form_extra_fields

    # R7 组织架构：部门下拉（按部门路径），空=未分配
    def pre_add_web(self, user=None):
        from myapp import db
        from myapp.models.model_department import Department
        from myapp.utils import tenant
        departments = sorted([[d.id, d.path] for d in db.session.query(Department).all()], key=lambda x: x[1])
        self.add_form_extra_fields['department_id'] = SelectField(
            _('部门'),
            widget=Select2Widget(),
            choices=[['', '未分配']] + departments,
            description=_('所属部门（组织架构）；留空=未分配'),
        )
        # 多租户开启后，非系统用户的组织架构（租户标识）只读，默认就是自己的 org
        if tenant.multi_tenant_enabled() and g.user is not None and not tenant.is_system_user(g.user):
            self.add_form_extra_fields['org'] = StringField(
                _('组织架构'),
                widget=BS3TextFieldWidget(),
                default=g.user.org,
                render_kw={'readonly': True},
                description=_('多租户开启后组织架构不可修改'),
            )

    pre_update_web = pre_add_web

    def pre_add_req(self, req_json, *args, **kwargs):
        if isinstance(req_json, dict) and str(req_json.get('department_id', '')).strip() == '':
            req_json['department_id'] = None
        self._check_tenant_org(req_json)
        return req_json

    pre_update_req = pre_add_req

    @staticmethod
    def _check_tenant_org(req_json):
        """多租户开启后，非系统用户不能把用户改到其他租户。"""
        from myapp.exceptions import MyappException
        from myapp.utils import tenant
        if not tenant.multi_tenant_enabled() or g.user is None or tenant.is_system_user(g.user):
            return
        if isinstance(req_json, dict) and 'org' in req_json and req_json.get('org') != g.user.org:
            raise MyappException('多租户开启后不能修改组织架构（租户标识）')

    # 添加默认gamma角色
    # @pysnooper.snoop()
    def post_add(self,user):
        from myapp import security_manager,db
        gamma_role = security_manager.find_role('Gamma')
        if gamma_role not in user.roles and not user.roles:
            user.roles.append(gamma_role)
            user.active=True
            db.session.commit()

    def post_update(self,user):
        # 如果修改了账户，要更改labelstudio中的账户
        self.post_add(user)

    def pre_add(self,user):
        user.first_name = user.username
        user.last_name = ''
        user.active=True
        err = validate_password_strength(user.password)
        if err:
            raise ValidationError(err)
        user.password = generate_password_hash(user.password)

    # @pysnooper.snoop()
    def pre_update(self,user):
        user.first_name = user.username
        user.last_name = ''
        if 'pbkdf2:sha256:' not in user.password:
            err = validate_password_strength(user.password)
            if err:
                raise ValidationError(err)
            user.password = generate_password_hash(user.password)

from flask_appbuilder.models.sqla.filters import BaseFilter


class TenantUser_Filter(BaseFilter):
    """多租户：MVC 用户列表按租户收窄（API 用户视图经 MyappSQLAInterface 统一过滤）。"""

    def apply(self, query, func):
        from myapp.utils import tenant
        return tenant.apply_tenant_filter(query, MyUser)


class MyUserRemoteUserModelView(MyUserRemoteUserModelView_Base,UserModelView):
    datamodel = SQLAInterface(MyUser)
    base_filters = [["id", TenantUser_Filter, lambda: []]]


from myapp.project import Myauthdbview
# myapp自带的角色和角色权限，自定义了各种权限
# 基础类fab-Security-Manager中 def load_user(self, pk):  是用来认证用户的
# before_request是user赋值给g.user
# @pysnooper.snoop()
class MyappSecurityManager(SecurityManager):

    user_model = MyUser
    rolemodelview = MyRoleModelView  #

    # Account password authentication
    userdbmodelview = MyUserRemoteUserModelView
    authdbview = Myauthdbview

    # 构建启动前工作，认证
    @staticmethod
    def before_request():
        g.user = current_user

    def __init__(self, appbuilder):
        super(MyappSecurityManager, self).__init__(appbuilder)
        # 添加从header中进行认证的方式
        self.lm.header_loader(self.load_user_from_header)

    # 使用header 认证，通过username名获取用户
    # @pysnooper.snoop()
    def load_user_from_header(self, authorization_value):
        # token=None
        # if 'token' in request.headers:
        #     token = request.headers['token']
        if authorization_value:
            from myapp import conf
            # username 免认证：AUTH_PLATFORM_ACCESS 全局开启，或通过 K8s 内部域名(kubeflow-dashboard)访问时放行
            is_k8s_internal = 'kubeflow-dashboard.infra' in (request.host or '')
            if len(authorization_value) < 40 and (conf.get('AUTH_PLATFORM_ACCESS', False) or is_k8s_internal):
                username = authorization_value
                if username:
                    user = self.find_user(username)
                    g.user = user
                    return user
            else:  # token 认证
                # 兼容无 header 的短 token：只有 payload.signature 两段时，补回固定的 HS256 header
                HS256_HEADER = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9'
                if authorization_value.count('.') == 1:
                    authorization_value = HS256_HEADER + '.' + authorization_value
                encoded_jwt = authorization_value.encode('utf-8')
                payload = jwt.decode(encoded_jwt, conf.get('JWT_PASSWORD', 'cube-studio'), algorithms=['HS256'])
                # if payload['iat'] > time.time():
                #     return
                # elif payload['exp'] < time.time():
                #     return
                # else:
                user = self.find_user(payload['sub'])
                g.user = user
                return user

    # 自定义登录用户
    def load_user(self, pk):
        user = self.get_user_by_id(int(pk))
        # set cookie
        return user


    # 注册security菜单栏下的子菜单和链接
    # @pysnooper.snoop()
    def register_views(self):

        # Security APIs
        self.appbuilder.add_api(self.security_api)

        # 放开 AUTH_DB 硬限制：按 AUTH_TYPE 走 FAB 标准初始化路径（G1-3）。
        # 各分支的 user/auth view 类由 FAB security.sqla.manager 按 MyUser datamodel 装配。
        if self.auth_type == AUTH_DB:
            self.user_view = self.userdbmodelview
            self.auth_view = self.authdbview()
        elif self.auth_type == AUTH_LDAP:
            self.user_view = self.userldapmodelview
            self.auth_view = self.authldapview()
        elif self.auth_type == AUTH_OAUTH:
            from myapp.security_auth_oauth import MyappAuthOAuthView  # 函数内延迟 import 防循环
            self.user_view = self.useroauthmodelview
            self.auth_view = MyappAuthOAuthView()
        elif self.auth_type == AUTH_REMOTE_USER:
            self.user_view = self.userremoteusermodelview
            self.auth_view = self.authremoteuserview()
        else:  # AUTH_OID 及未点名类型：走 FAB 标准 OID 路径
            self.user_view = self.useroidmodelview
            self.auth_view = self.authoidview()

        self.appbuilder.add_view_no_menu(self.auth_view)

        # G1-1 注册角色管理视图（MyRoleModelView，route_base=/roles，FAB 权限驱动菜单可见性）
        self.appbuilder.add_view(
            self.rolemodelview,
            "角色管理",
            icon="fa-group",
            label=_("角色管理"),
            category="Security",
            category_icon="fa-cogs",
        )

    # @pysnooper.snoop()
    def add_org_user(self,username,first_name,last_name,org,email,roles,password="",hashed_password=""):
        """
            Generic function to create user
        """
        try:
            user = self.user_model()
            user.first_name = first_name
            user.org = org
            user.last_name = last_name
            user.username = username
            user.email = email
            user.active = True
            user.roles+=roles   # 添加默认注册角色
            if password:
                user.password = generate_password_hash(password)  # 自动注册停止明文入库
            if hashed_password:
                user.password = generate_password_hash(hashed_password)
            self.get_session.add(user)
            self.get_session.commit()

            return user
        except Exception:
            self.get_session.rollback()
            return False


    # Authentik 统一认证（AUTH_OAUTH）：OIDC 登录 JIT 供给。
    # 复用键 = email（userinfo['email']）；复用行不动角色（防误降级），新建行按 AUTH_ROLE_MAP 映射 groups claim。
    def get_oauth_user_info(self, provider, resp):
        # FAB 默认分支对未知 provider 返回 {}——authentik 必须真实取 userinfo（email/groups/org）
        if provider == 'authentik':
            # OIDC 无 api_base_url（FAB 风格的 .get('userinfo') 会拼不出 URL）；
            # userinfo 端点来自 server_metadata（authorize_access_token 时 authlib 已加载）
            import requests
            remote = self.oauth_remotes[provider]
            url = remote.server_metadata.get('userinfo_endpoint')
            if not url:
                raise RuntimeError('Authentik OIDC metadata 缺少 userinfo_endpoint')
            token = resp.get('access_token')
            me = requests.get(url, headers={'Authorization': f'Bearer {token}'}, timeout=15)
            me.raise_for_status()
            data = me.json()
            return {
                'email': data.get('email'),
                'groups': data.get('groups') or [],
                'org': data.get('org'),
            }
        return super().get_oauth_user_info(provider, resp)

    # 全量登出（RP-initiated logout）：回调时保存 id_token（end_session 的 id_token_hint）与
    # IdP 的 end_session_endpoint（取自登录时已加载的 OIDC discovery，登出不再发网络请求）。
    # 缺任一即协议/配置错误，显式报错（登录不建半截会话）。
    def set_oauth_session(self, provider, oauth_response):
        if provider != 'authentik':
            super().set_oauth_session(provider, oauth_response)
            return
        id_token = oauth_response.get('id_token')
        if not id_token:
            raise RuntimeError('Authentik OIDC 回调缺少 id_token，无法执行全量登出')
        remote = self.oauth_remotes[provider]
        end_session = (remote.server_metadata or {}).get('end_session_endpoint')
        if not end_session:
            raise RuntimeError('Authentik OIDC metadata 缺少 end_session_endpoint，无法执行全量登出')
        super().set_oauth_session(provider, oauth_response)
        session['oauth_logout'] = {'id_token': id_token, 'end_session': end_session}

    def auth_user_oauth(self, userinfo):
        from myapp import conf
        userinfo = userinfo or {}
        email = userinfo.get('email')
        if not email:
            raise ValueError('OIDC userinfo 缺少 email，无法供给用户')
        # 大小写不敏感复用（对齐 LS 侧 email__iexact 语义，PG 大小写敏感排序下防重复建号）
        from sqlalchemy import func
        from myapp import db
        user = db.session.query(self.user_model).filter(
            func.lower(self.user_model.email) == email.lower()).first()
        if user is None:
            user = self.auth_user_remote_org_user(
                username=email,
                email=email,
                org_name=userinfo.get('org', '') or '',
            )
            if not user:
                return None
        # 每次登录按 groups claim 对齐 AUTH_ROLE_MAP 内的角色：
        # 组内 → 授予映射角色；组外 → 移除映射角色（映射外的角色不动，防误伤手工授权）
        groups = userinfo.get('groups') or []
        if isinstance(groups, str):
            groups = [g.strip() for g in groups.split(',') if g.strip()]
        for group_name, fab_role in (conf.get('AUTH_ROLE_MAP') or {}).items():
            role = self.find_role(fab_role)
            if not role:
                continue
            if group_name in groups:
                if role not in user.roles:
                    user.roles.append(role)
            elif role in user.roles:
                user.roles.remove(role)
        self.get_session.commit()
        if not user.is_active:
            return None
        self.update_user_auth_stat(user)
        return user

    # 添加数据库用户
    # @pysnooper.snoop()
    def auth_user_remote_org_user(self, username,org_name='',password='',hashed_password='',email='',first_name='',last_name=''):
        if not username:
            return None
        # 查找用户
        from myapp import conf
        user = self.find_user(username=username)
        # 添加以组织同名的角色，同时添加上级角色

        # 如果用户不存在就注册用户
        if user is None:
            user = self.add_org_user(
                username=username,
                first_name=first_name if first_name else username,
                last_name=last_name if last_name else username,
                password=password,
                hashed_password=hashed_password,
                org=org_name,               # 添加组织架构
                email=username + f"@{conf.get('APP_NAME','cube-studio').replace(' ','').lower()}.com" if not email else email,
                roles=[self.find_role(self.auth_user_registration_role)] if self.find_role(self.auth_user_registration_role) else []  #  org_role   添加gamma默认角色,    组织架构角色先不自动添加
            )
        elif not user.is_active:  # 如果用户未激活不允许接入
            print(LOGMSG_WAR_SEC_LOGIN_FAILED.format(username))
            return None
        if user:
            user.org = org_name if org_name else user.org
            user.email = email if email else user.email
            user.first_name = first_name if first_name else user.first_name
            user.last_name = last_name if last_name else user.last_name

            gamma_role = self.find_role(self.auth_user_registration_role)
            if gamma_role and gamma_role not in user.roles:
                user.roles.append(gamma_role)

            # 更新用户信息
            if org_name:
                user.org = org_name    # 更新组织架构字段
                # org_role = self.add_role(org_name)
                # if org_role not in user.roles:
                #     user.roles.append(org_role)

            self.update_user_auth_stat(user)

        return user

    def has_access(self, permission_name: str, view_name: str) -> bool:
        # G1-1 RBAC 灰度：开关关时与现状逐字节一致（登录/JWT 恒放行，未登录拒绝）
        if not self._rbac_enabled():
            if current_user.is_authenticated:
                return True
            elif current_user_jwt:
                return True
            else:
                return False
        # 开关开：admin 恒过、非 admin 按 role→permission 矩阵校验
        user = g.user if (g.user is not None and getattr(g.user, 'is_authenticated', False)) else current_user_jwt
        return self._rbac_check(user, permission_name, view_name)

    def can_access(self, permission_name, view_name):
        # G1-1 RBAC 灰度：开关关时与现状一致；开启时按矩阵校验
        if not self._rbac_enabled():
            user = g.user
            if user is None or getattr(user, 'is_anonymous', True):
                return False
            return True
        return self._rbac_check(g.user, permission_name, view_name)

    @staticmethod
    def _rbac_enabled() -> bool:
        from myapp import conf
        return bool(conf.get('ENABLE_RBAC', False))

    @staticmethod
    def _is_admin_user(user) -> bool:
        roles = getattr(user, 'roles', None) or []
        return any(str(getattr(r, 'name', '')).lower() == 'admin' for r in roles)

    def _rbac_check(self, user, permission_name: str, view_name: str) -> bool:
        # admin 恒通过；未登录拒绝；非 admin 走 FAB role→permission 矩阵（exist_permission_on_roles）
        if user is None or getattr(user, 'is_anonymous', True):
            return False
        if self._is_admin_user(user):
            return True
        role_ids = [r.id for r in getattr(user, 'roles', None) or [] if r.id]
        if not role_ids:
            return False
        return self.exist_permission_on_roles(view_name, permission_name, role_ids)

    def user_view_menu_names(self, permission_name: str):
        return []

    def merge_perm(self, permission_name, view_menu_name):
        return None

    # G1-1 存量角色初始授权矩阵（幂等写入 role→permissionview 绑定）。
    # 范围裁决（在案）：Gamma = list/show 全覆盖 + 业务视图 add/edit/delete
    #   （排除安全/管理域视图）；Public = list/show 全覆盖（只读）。
    #   Admin 恒过不在矩阵内（_rbac_check 直接放行）；安全/管理域视图保持 admin-only；
    #   project_user 项目组成员管理是 creator 自助操作，归业务域而非 admin 域。
    _ADMIN_DOMAIN_HINTS = (
        'role', 'user', 'permission', 'viewmenu', 'registeruser',
        'cluster', 'node', 'storage', 'total', 'resource', 'k8s', 'security', 'log',
    )
    _READ_PERMS = {'can_list', 'can_show'}
    _WRITE_PERMS = {'can_add', 'can_edit', 'can_delete'}

    @classmethod
    def _is_admin_domain(cls, view_menu_name):
        name = (view_menu_name or '').lower()
        if 'project_user' in name:   # 项目组内用户管理归业务域（creator 自助）
            return False
        return any(h in name for h in cls._ADMIN_DOMAIN_HINTS)

    def seed_rbac_matrices(self):
        """幂等：为 Gamma/Public 绑定初始授权矩阵（缺矩阵则激活即视为拒绝）。"""
        gamma = self.find_role('Gamma')
        public = self.find_role('Public')
        if not gamma or not public:
            return
        pvs = self.get_session.query(self.permissionview_model).all()
        for pv in pvs:
            perm_name = pv.permission.name
            menu_name = pv.view_menu.name or ''
            is_admin_domain = self._is_admin_domain(menu_name)
            if perm_name in self._READ_PERMS and not is_admin_domain:
                if pv not in gamma.permissions:
                    gamma.permissions.append(pv)
                if pv not in public.permissions:
                    public.permissions.append(pv)
            elif perm_name in self._WRITE_PERMS and not is_admin_domain:
                if pv not in gamma.permissions:
                    gamma.permissions.append(pv)
        self.get_session.commit()

    def sync_role_definitions(self):
        self.add_role("Admin")
        self.add_role("Gamma")
        self.add_role("Public")
        self.get_session.commit()
        # 授权矩阵依赖 permissionview 行已建（cli init 先 add_permissions(update_perms=True)）
        self.seed_rbac_matrices()

    @classmethod
    def get_join_projects_id(self,session):
        from myapp.models.model_team import Project_User
        if g.user:
            project_users = session.query(Project_User).filter(Project_User.user_id == User.get_user_id()).all()

            projects_id = [project_user.project_id for project_user in project_users if project_user.project.type=='org']
            return projects_id
        else:
            return []

    @classmethod
    def get_join_projects(self,session):
        from myapp.models.model_team import Project_User
        if g.user:
            project_users = session.query(Project_User).filter(Project_User.user_id == g.user.id).all()
            return [project_user.project for project_user in project_users if project_user.project.type=='org']
        else:
            return []

    @classmethod
    def get_create_pipeline_ids(self,session):
        from myapp.models.model_job import Pipeline
        if g.user:
            pipeline_ids = session.query(Pipeline.id).filter(Pipeline.created_by_fk == User.get_user_id()).all()
            pipeline_ids = [pipeline_id[0] for pipeline_id in pipeline_ids]
            return pipeline_ids
        else:
            return []

    @classmethod
    def get_all_namespace(self,session):
        from myapp.models.model_team import Project
        all_namespaces = []
        projects = session.query(Project).all()
        for project in projects:
            all_namespaces.append(project.notebook_namespace)
            all_namespaces.append(project.pipeline_namespace)
            all_namespaces.append(project.service_namespace)
            all_namespaces.append(project.automl_namespace)

        all_namespaces = list(set(all_namespaces))
        return all_namespaces

    @classmethod
    def get_all_notebook_namespace(self,session):
        from myapp.models.model_team import Project
        all_namespaces = []
        projects = session.query(Project).all()
        for project in projects:
            all_namespaces.append(project.notebook_namespace)
        all_namespaces = list(set(all_namespaces))
        return all_namespaces

    @classmethod
    def get_all_pipeline_namespace(self,session):
        from myapp.models.model_team import Project
        all_namespaces = []
        projects = session.query(Project).all()
        for project in projects:
            all_namespaces.append(project.pipeline_namespace)
        all_namespaces = list(set(all_namespaces))
        return all_namespaces

    @classmethod
    def get_all_service_namespace(self,session):
        from myapp.models.model_team import Project
        all_namespaces = []
        projects = session.query(Project).all()
        for project in projects:
            all_namespaces.append(project.service_namespace)
        all_namespaces = list(set(all_namespaces))
        return all_namespaces

    @classmethod
    def get_all_automl_namespace(self,session):
        from myapp.models.model_team import Project
        all_namespaces = []
        projects = session.query(Project).all()
        for project in projects:
            all_namespaces.append(project.automl_namespace)
        all_namespaces = list(set(all_namespaces))
        return all_namespaces
