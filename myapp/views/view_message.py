import logging

from flask import g, request
from flask_appbuilder.actions import action
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _
from sqlalchemy import or_

from myapp import app, appbuilder, db, conf
from myapp.models.model_message import Message

from .base import MyappFilter
from .baseApi import MyappModelRestApi
from .baseSQLA import MyappSQLAInterface as SQLAInterface

logger = logging.getLogger(__name__)

# G3-2 报警消息记录（04-管理.md G3-2）：消息中心只读列表 + 未读轮询 + 标记已读 + 报警转发入口。
# /message_modelview/api 已在 check_login 白名单预留（供 pushgateway/alertmanager 无登录推送）——
# 读接口需显式鉴权（未登录 401），写接口(alert)为对外的平台级告警入口。


class Message_Filter(MyappFilter):
    """消息可见性：非 admin 只能看到自己的定向消息 + 平台广播(all)；admin 全量。"""

    def apply(self, query, func):
        user = getattr(g, 'user', None)
        if user is not None and user.is_admin():
            return query
        username = user.username if user is not None else ''
        return query.filter(or_(Message.receiver == username, Message.receiver == 'all'))


def _current_user():
    user = getattr(g, 'user', None)
    if user is None or not getattr(user, 'is_authenticated', True):
        return None
    return user


def _user_message_rows(query, user):
    # 供 unread/read 复用：非 admin 按可见性收窄
    if not user.is_admin():
        query = query.filter(or_(Message.receiver == user.username, Message.receiver == 'all'))
    return query


class Message_ModelView(MyappModelRestApi):
    route_base = '/message_modelview/api'
    label_title = _('消息中心')
    datamodel = SQLAInterface(Message)

    # 消息 append-only 只读：无 add/edit/delete 能力声明
    base_permissions = ['can_list', 'can_show']
    base_filters = [["id", Message_Filter, lambda: []]]
    base_order = ('id', 'desc')
    order_columns = ['id', 'created_on']
    list_columns = ['level', 'title', 'message', 'source', 'receiver', 'unread', 'status', 'err_msg', 'create_time']
    show_columns = ['id', 'level', 'title', 'message', 'source', 'receiver', 'unread', 'status', 'err_msg', 'link', 'created_on']

    label_columns = {
        "level": _("级别"),
        "title": _("标题"),
        "message": _("内容"),
        "source": _("来源"),
        "receiver": _("接收人"),
        "unread": _("未读"),
        "status": _("推送状态"),
        "err_msg": _("失败原因"),
        "link": _("链接"),
        "create_time": _("时间"),
        "created_on": _("创建时间"),
    }

    @expose_api(description="首页未读消息轮询", url="/unread", methods=["GET"])
    def unread(self):
        user = _current_user()
        if not user:
            return self.response_error(401, message='no login')
        query = _user_message_rows(db.session.query(Message), user).filter(
            Message.unread == True)  # noqa: E712
        count = query.count()
        rows = query.order_by(Message.id.desc()).limit(30).all()
        back = []
        for row in rows:
            back.append({
                "id": row.id, "level": row.level, "title": row.title,
                "message": row.message, "source": row.source, "link": row.link,
                "status": row.status, "time": row.create_time,
            })
        return {"status": 0, "message": "success",
                "result": {"count": count, "rows": back}}

    @expose_api(description="首页未读轮询开关配置", url="/cfg", methods=["GET"])
    def cfg(self):
        return {"status": 0, "message": "success",
                "result": {"enabled": bool(conf.get('ENABEL_ALERT_HOMEPAGE', False))}}

    @expose_api(description="标记已读(可多id,逗号分隔)", url="/read/<id>", methods=["POST"])
    def read(self, id):
        user = _current_user()
        if not user:
            return self.response_error(401, message='no login')
        ids = [x.strip() for x in str(id).split(',') if x.strip().isdigit()]
        if not ids:
            return self.response_error(400, message='缺少消息id')
        rows = _user_message_rows(db.session.query(Message), user).filter(
            Message.id.in_([int(x) for x in ids])).all()
        for row in rows:
            if row.receiver == 'all' or row.receiver == user.username or user.is_admin():
                row.unread = False
        db.session.commit()
        return {"status": 0, "message": "success", "result": {"ok": len(rows)}}

    @action("mark_read", "标记已读", "把选中的消息标记为已读", "fa-check", single=False)
    def mark_read(self, items):
        user = _current_user()
        if not user:
            return {"ok": False, "message": "未登录"}
        for row in items:
            if row.receiver == 'all' or row.receiver == user.username or user.is_admin():
                row.unread = False
        db.session.commit()
        return {"ok": True, "message": "已标记 %d 条为已读" % len(items)}

    @expose_api(description="报警/推送转发入口(pushgateway/alertmanager)", url="/alert", methods=["POST"])
    def alert(self):
        """外部告警入口：alertmanager webhook(带 alerts 数组) 或简化 {title,message,level}。
        同写 message 表（receiver=all 平台广播）+ 经 G3-1 渠道转发。未登录开放（白名单预留）。"""
        token = conf.get('PUSH_ALERT_TOKEN', '')
        if token:
            got = request.headers.get('X-Alert-Token', '') or request.args.get('token', '')
            if got != token:
                return self.response_error(401, message='alert token 错误')
        from myapp.utils.push import push_alert
        data = request.get_json(silent=True) or {}
        if data.get('alerts'):
            count = 0
            for alert in data['alerts']:
                labels = alert.get('labels', {}) or {}
                annotations = alert.get('annotations', {}) or {}
                title = labels.get('alertname', _('平台告警'))
                message = annotations.get('description') or annotations.get('summary') or ''
                status = alert.get('status', 'firing')
                level = 'error' if status != 'firing' else 'warning'
                push_alert(title, message, level=level, source='pushgateway')
                count += 1
            return {"status": 0, "message": "success", "result": {"ok": count}}
        title = str(data.get('title', _('平台告警')))[:200]
        message = str(data.get('message', data.get('content', '')))
        level = str(data.get('level', 'warning'))
        push_alert(title, message, level=level, source=data.get('source', 'pushgateway'))
        return {"status": 0, "message": "success", "result": {"ok": 1}}


appbuilder.add_api(Message_ModelView)