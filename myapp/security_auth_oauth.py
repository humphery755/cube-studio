# Authentik 统一认证（AUTH_OAUTH 分支）：自定义 OAuth 登录视图。
# 1) 登录页 302 直跳 /login/authentik（"登录直接用 Authentik"）；
# 2) /login/api/ token 登录端点迁入——原定义在 AuthDB 分支视图（Myauthdbview），
#    切 AUTH_OAUTH 后该视图不再注册，端点必须随本视图注册（k8s watch/集成脚本依赖）。
import logging
from urllib.parse import urlencode

from flask import flash, g, redirect, request, session, jsonify
from flask_login import login_user, logout_user
from flask_appbuilder import expose
from flask_appbuilder.security.views import AuthOAuthView


class MyappAuthOAuthView(AuthOAuthView):
    login_template = "appbuilder/general/security/login_oauth.html"

    # Authentik 统一认证：交互式登录一律经 Authentik（GET /login/ 直跳，无密码交互入口），
    # 自动化组件（airflow dag_factory 等）仍以 form POST /login/ 登录——保留密码认证
    # 通道（设计 §8-3 自动化脚本行为与切换前一致）；API 侧 token 登录走 /login/api/。
    # 注意：FAB 按方法的 _urls 列表注册路由——必须保留父类全部三个 @expose 装饰器，
    # 否则 /login/<provider>（authorize 跳转目标）随覆写消失导致 302 落 404。
    @expose("/login/", methods=["GET", "POST"])
    @expose("/login/<provider>", methods=["GET", "POST"])
    @expose("/login/<provider>/<register>", methods=["GET", "POST"])
    def login(self, provider=None):
        if g.user is not None and getattr(g.user, 'is_authenticated', False):
            return redirect(self.appbuilder.get_url_for_index)
        if provider is None:
            # 自动化兼容通道：form POST 密码认证（成功 302 首页；失败继续直跳 Authentik）
            if request.method == 'POST':
                username = request.form.get('username', '')
                password = request.form.get('password', '')
                if username and password:
                    user = self.appbuilder.sm.auth_user_db(username, password)
                    if user:
                        login_user(user, remember=False)
                        return redirect(self.appbuilder.get_url_for_index)
            return redirect('/login/authentik')
        return super().login(provider)

    # 全量登出（RP-initiated logout）：清平台本地会话后跳 Authentik end_session_endpoint，
    # 带 id_token_hint（标识 IdP 会话）与 post_logout_redirect_uri（回平台登录页）；
    # Authentik 结束会话后再访问 /login/ 落到 Authentik 登录页，不再静默重登。
    # 前端跳 /logout（无尾斜杠），FAB 默认只注册 /logout/——两个都注册。
    @expose("/logout")
    @expose("/logout/")
    def logout(self):
        context = session.pop('oauth_logout', None)
        session.pop('oauth', None)
        logout_user()
        login_url = request.host_url.rstrip('/') + '/login/'
        if not context:
            # 非 OIDC 建立的会话（form POST 密码通道 / token 登录）没有 IdP 会话可结束
            return redirect(login_url)
        params = {'id_token_hint': context['id_token'],
                  'post_logout_redirect_uri': login_url}
        return redirect('%s%s%s' % (context['end_session'],
                                    '&' if '?' in context['end_session'] else '?',
                                    urlencode(params)))

    @expose("/login/api/", methods=["GET", "POST"])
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
        return jsonify({
            "status": 1,
            "message": '缺少 token',
            "result": {}
        })
