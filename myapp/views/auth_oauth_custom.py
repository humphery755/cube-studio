# Authentik 统一认证（AUTH_OAUTH 分支）：自定义 OAuth 登录视图。
# 1) 登录页 302 直跳 /login/authentik（"登录直接用 Authentik"）；
# 2) /login/api/ token 登录端点迁入——原定义在 AuthDB 分支视图（Myauthdbview），
#    切 AUTH_OAUTH 后该视图不再注册，端点必须随本视图注册（k8s watch/集成脚本依赖）。
import logging

from flask import flash, g, redirect, request, session, jsonify
from flask_login import login_user
from flask_appbuilder import expose
from flask_appbuilder.security.views import AuthOAuthView


class MyappAuthOAuthView(AuthOAuthView):
    login_template = "appbuilder/general/security/login_oauth.html"

    # Authentik 统一认证：交互式登录一律经 Authentik（无密码交互入口），
    # API 侧 token 登录走 /login/api/（行为与 AuthDB 版逐字节一致）。
    # 注意：FAB 按方法的 _urls 列表注册路由——必须保留父类全部三个 @expose 装饰器，
    # 否则 /login/<provider>（authorize 跳转目标）随覆写消失导致 302 落 404。
    @expose("/login/", methods=["GET", "POST"])
    @expose("/login/<provider>", methods=["GET", "POST"])
    @expose("/login/<provider>/<register>", methods=["GET", "POST"])
    def login(self, provider=None):
        if g.user is not None and getattr(g.user, 'is_authenticated', False):
            return redirect(self.appbuilder.get_url_for_index)
        if provider is None:
            return redirect('/login/authentik')
        return super().login(provider)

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
