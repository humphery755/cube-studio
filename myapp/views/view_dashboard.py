"""数据大屏接口（DOC-27）：/dashboard/api/layout 与 /dashboard/api/widget/<widget_id>（GET）。

数据与图表由 Apache Superset 承载（嵌入仪表盘 + guest token 行级裁剪），平台只做布局与令牌适配，
实现见 myapp/utils/py/py_dashboard.py。Superset 配置缺失/不可达显式抛错（不静默返回空组件）。
"""
import logging

from flask import g, request
from flask_appbuilder.baseviews import expose_api

from myapp import app, appbuilder
from myapp.utils.py import py_dashboard
from .baseFormApi import MyappFormRestApi

conf = app.config
logger = logging.getLogger(__name__)


class Dashboard(MyappFormRestApi):
    route_base = '/dashboard/api'

    def _current_user(self):
        # 会话/测试上下文里 g.user 可能未注入（未登录由平台登录态中间件重定向），显式报错而非返回空大屏
        return getattr(g, 'user', None)

    @expose_api(description="数据大屏布局：title/subtitle + groups->rows->columns(url/ratio)", url="/layout", methods=["GET"])
    def layout(self):
        result = py_dashboard.layout_payload(self._current_user())
        return {'status': 0, 'message': 'success', 'result': result}

    @expose_api(description="数据大屏单个组件：Superset 嵌入配置（guest token 含行级裁剪）", url="/widget/<widget_id>", methods=["GET"])
    def widget(self, widget_id):
        result = py_dashboard.widget_payload(widget_id, self._current_user())
        return {'status': 0, 'message': 'success', 'result': result}


appbuilder.add_api(Dashboard)
