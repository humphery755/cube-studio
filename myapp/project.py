from werkzeug.security import check_password_hash
from flask_appbuilder.security.views import AuthDBView
from flask_appbuilder.security.views import expose
from flask_appbuilder.const import LOGMSG_WAR_SEC_LOGIN_FAILED
from flask import send_file, jsonify
import os

# 资源对象定位：(id参数名, 模型, 类型中文)——push_resource_apply/approve 复用
_RESOURCE_OBJECTS = (
    ('notebook_id', 'Notebook', 'notebook'),
    ('pipeline_id', 'Pipeline', '任务流'),
    ('task_id', 'Task', '任务'),
    ('service_id', 'InferenceService', '推理服务'),
)


def _resolve_resource_object(notebook_id=None, pipeline_id=None, task_id=None, service_id=None):
    """按传入 id 定位资源对象与类型名；全部缺省返回 (None, '')。"""
    from myapp import db
    from myapp.models.model_job import Task, Pipeline
    from myapp.models.model_notebook import Notebook
    from myapp.models.model_serving import InferenceService
    models = {'Notebook': Notebook, 'Pipeline': Pipeline, 'Task': Task,
              'InferenceService': InferenceService}
    for id_value, model_name, type_label in _RESOURCE_OBJECTS:
        if id_value:
            obj = db.session.query(models[model_name]).get(id_value)
            if not obj:
                raise ValueError('%s id=%s 不存在' % (model_name, id_value))
            return obj, type_label
    return None, ''


def _resource_describe(obj, type_label):
    """资源申请/审批消息里的资源描述串。"""
    return '%s：CPU %s核/内存 %s/GPU %s' % (
        type_label,
        getattr(obj, 'resource_cpu', '-') or '-',
        getattr(obj, 'resource_memory', '-') or '-',
        getattr(obj, 'resource_gpu', '-') or '-',
    )


# 推送资源申请消息：构造申请描述，推送审批人（审批人经接收人→渠道映射匹配 PUSH_CHANNELS）
def push_resource_apply(notebook_id=None, pipeline_id=None, task_id=None, service_id=None,
                        receivers=None, describe=None, **kwargs):
    from myapp.utils.push import push
    obj, type_label = _resolve_resource_object(notebook_id, pipeline_id, task_id, service_id)
    if not obj:
        receivers = receivers or ['admin']
        push(receivers, '资源申请', describe or '收到资源申请（未关联资源对象）',
             source='approval', level='warning', link=kwargs.get('link'))
        return
    username = getattr(obj, 'created_by', '') or kwargs.get('username', '')
    content = describe or ('用户%s申请%s' % (username, _resource_describe(obj, type_label)))
    # 未显式指定审批人时按平台管理员审批（receiver token 'admin' 经渠道映射投递）
    push(receivers or ['admin'], '资源申请审批', content,
         source='approval', level='warning', link=kwargs.get('link'))


# 推送资源审批消息：审批结果通知申请人
def push_resource_approve(notebook_id=None, pipeline_id=None, task_id=None, service_id=None,
                          receivers=None, result='approved', describe=None, **kwargs):
    from myapp.utils.push import push
    obj, type_label = _resolve_resource_object(notebook_id, pipeline_id, task_id, service_id)
    verdict = '已通过' if result == 'approved' else '被拒绝'
    if not obj:
        content = describe or ('资源申请审批%s' % verdict)
    else:
        username = getattr(obj, 'created_by', '') or ''
        content = describe or ('用户%s申请的%s审批%s' % (
            username, _resource_describe(obj, type_label), verdict))
    # 结果通知申请人；未显式指定接收人时按资源创建人
    push(receivers or ([getattr(obj, 'created_by', '')] if obj else ['admin']),
         '资源审批结果', content, source='approval', level='warning', link=kwargs.get('link'))


# 推送给管理员消息的函数
def push_admin(message):
    from myapp.utils.push import push
    message = str(message or '')
    push(['admin'], message.split('\n')[0][:200], message, source='admin', level='warning')


# 推送消息给用户的函数
def push_message(receivers, message, link=None):
    from myapp.utils.push import push
    if isinstance(receivers, str):
        receivers = [x.strip() for x in receivers.replace('，', ',').split(',') if x.strip()]
    message = str(message or '')
    push(receivers, message.split('\n')[0][:200], message, source='message', link=link)


import logging
from flask import flash, g, redirect, request, session
from flask_login import login_user, logout_user
from flask_appbuilder.security.forms import LoginForm_db


# 账号密码登录方式的登录界面

class Myauthdbview(AuthDBView):
    login_template = "appbuilder/general/security/login_db.html"

    @expose("/login/api/", methods=["GET", "POST"])
    # @pysnooper.snoop(watch_explode=('form',))
    def login_api(self):
        request_data = request.args.to_dict()
        if request.get_json(silent=True):
            request_data.update(request.get_json(silent=True))
        token = request_data.get('token', '')
        uuid = request_data.get('uuid', '')
        if token:
            user = self.appbuilder.sm.find_user(token)
            if user:
                login_user(user, remember=True)
                if uuid:
                    user.org = uuid
                    from myapp import db, app
                    db.session.commit()

                return jsonify({
                    "status": 0,
                    "message": '登录成功',
                    "result": {}
                })
            else:
                return jsonify({
                    "status": 1,
                    "message": '未发现用户',
                    "result": {}
                })

    @expose("/login/", methods=["GET", "POST"])
    def login(self):
        request_data = request.args.to_dict()
        comed_url = request_data.get('login_url', '')

        if 'username' in request_data:
            if request_data.get('username'):
                username = request_data.get('username')
                user = self.appbuilder.sm.find_user(username)
                if user:
                    login_user(user, remember=True)
                    if comed_url:
                        return redirect(comed_url)
                    return redirect(self.appbuilder.get_url_for_index)
        # 如果已经登录了，那么直接进去首页
        if g.user is not None and g.user.is_authenticated:
            return redirect(self.appbuilder.get_url_for_index)

        form = LoginForm_db()
        # 如果提交请求。就是认证
        if form.validate_on_submit():
            username = form.username.data
            import re
            if not re.match('^[a-z][a-z0-9\-]*[a-z0-9]$',username):
                flash('用户名只能由小写字母、数字、-组成',"warning")
                return redirect(self.appbuilder.get_url_for_login)

            # 密码加密
            password = form.password.data
            # 惰性导入锁定工具（security 模块顶层会 import project，避免循环）
            from myapp.security import is_login_locked, unlock_login, maybe_lock_after_fail
            # 根据用户名登录
            user = self.appbuilder.sm.find_user(username=username)
            if user is None:
                # 根据用户邮箱登录
                user = self.appbuilder.sm.find_user(email=username)
            if user is None:
                logging.info(LOGMSG_WAR_SEC_LOGIN_FAILED.format(username))
            # 用户未激活报错
            elif not user.is_active:
                flash('发现用户%s已存在，但未激活，请联系管理员激活' % username, "warning")
                return redirect(self.appbuilder.get_url_for_login)
            # 连续失败锁定：锁定期内拒绝登录并给出剩余时间（消费 fail_login_count）
            elif is_login_locked(user.username):
                remaining_sec = is_login_locked(user.username)
                minutes = max(1, int((remaining_sec + 59) // 60))
                flash('登录失败次数过多，账号已锁定，请在%d分钟后重试' % minutes, "warning")
                return redirect(self.appbuilder.get_url_for_login)
            # 校验是否和加密密码对应
            elif check_password_hash(user.password, password):
                unlock_login(user.username)
                self.appbuilder.sm.update_user_auth_stat(user, True)
            # 校验是否和明文密码对应（兼容历史明文行）
            elif user.password == password:
                unlock_login(user.username)
                self.appbuilder.sm.update_user_auth_stat(user, True)
            else:
                self.appbuilder.sm.update_user_auth_stat(user, False)
                logging.info(LOGMSG_WAR_SEC_LOGIN_FAILED.format(username))
                # 连续失败达到阈值则触发锁定
                locked_remaining = maybe_lock_after_fail(user.username, user)
                user = None
                if locked_remaining:
                    minutes = max(1, int((locked_remaining + 59) // 60))
                    flash('登录失败次数过多，账号已锁定，请在%d分钟后重试' % minutes, "warning")
                    return redirect(self.appbuilder.get_url_for_login)

            if not user:
                import re
                # 查看用户不存在还是密码不对
                user = self.appbuilder.sm.find_user(username)
                if user:
                    # 有用户，但是密码不对
                    flash('发现用户%s已存在，但输入密码不对' % username, "warning")

                    return redirect(self.appbuilder.get_url_for_login)
                else:
                    # 不自动创建，联系管理员创建
                    # flash('未发现%s用户，联系管理员创建' % form.username.data, "warning")
                    # return redirect(self.appbuilder.get_url_for_login)
                    # 没有用户的时候自动注册用户
                    user = self.appbuilder.sm.auth_user_remote_org_user(username=username, org_name='', password=password)   # hashed_password=password可以密文存储
                    flash('发现用户%s不存在，已自动注册' % username, "warning")
                    # # 如果不想让用户自动登录可以使用这里
                    # user.active = False
                    # from myapp import db
                    # db.session.commit()
                    # flash('发现用户%s不存在，已自动注册，请联系管理员激活' % username, "warning")
                    # return redirect(self.appbuilder.get_url_for_login)


            login_user(user, remember=True)
            from myapp import event_logger
            event_logger.log(user_id=user.id,action='login',duration_ms=10)
            # 添加到public项目组
            from myapp.security import MyUserRemoteUserModelView_Base
            user_view = MyUserRemoteUserModelView_Base()
            user_view.post_add(user)

            # 拷贝示例数据
            import shutil

            user_workspace = f'/data/k8s/kubeflow/pipeline/workspace/{username}'
            os.makedirs(user_workspace,exist_ok=True)
            if not os.path.exists(os.path.join(user_workspace,'pipeline')):
                os.makedirs(os.path.join(user_workspace,'pipeline'),exist_ok=True)
                shutil.copytree(f'myapp/example/pipeline',f'/data/k8s/kubeflow/pipeline/workspace/{username}/pipeline/example')
            else:
                # 增量下发样例：只补缺失文件，不覆盖用户已改动的样例、不删除用户文件
                from myapp.utils.sync_example import sync_example_files
                sync_example_files('myapp/example/pipeline', os.path.join(user_workspace, 'pipeline', 'example'))

            return redirect(comed_url if comed_url else self.appbuilder.get_url_for_index)


        return self.render_template(
            self.login_template, title=self.title, form=form, appbuilder=self.appbuilder
        )

    @expose('/logout')
    def logout(self):
        login_url = request.host_url.strip('/') + '/login/'
        session.pop('user', None)
        g.user = None
        logout_user()
        return redirect(login_url)


