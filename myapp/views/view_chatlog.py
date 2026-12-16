from flask import g, jsonify, make_response, request
from flask_appbuilder.baseviews import expose_api
from flask_babel import lazy_gettext as _

from myapp import app, appbuilder, db
from myapp.models.model_chat import ChatLog
from myapp.views.base import MyappFilter
from myapp.views.baseApi import MyappModelRestApi
from myapp.views.baseSQLA import MyappSQLAInterface as SQLAInterface

conf = app.config


class ChatLog_Filter(MyappFilter):
    """问答记录按用户隔离：普通用户只能看到自己的记录，管理员全量"""

    def apply(self, query, func):
        if g.user.is_admin():
            return query
        return query.filter(self.model.username == g.user.username)


class ChatLog_ModelView_Api(MyappModelRestApi):
    datamodel = SQLAInterface(ChatLog)
    route_base = '/chatlog_modelview/api'
    label_title = _('问答记录')
    base_permissions = ['can_list', 'can_show', 'can_edit', 'can_delete']
    base_order = ("id", "desc")
    order_columns = ['id']
    base_filters = [["id", ChatLog_Filter, lambda: []]]

    list_columns = ['id', 'username', 'chat_id', 'query', 'answer', 'manual_feedback',
                    'answer_status', 'answer_cost', 'created_on']
    show_columns = list_columns + ['err_msg', 'changed_on']
    search_columns = ['username', 'chat_id', 'query', 'answer_status', 'manual_feedback', 'created_on']
    spec_label_columns = {
        "query": _("问题"),
        "answer": _("回答"),
        "manual_feedback": _("反馈"),
        "answer_status": _("回答状态"),
        "answer_cost": _("耗时"),
        "err_msg": _("报错消息"),
    }
    cols_width = {
        "query": {"type": "ellip2", "width": 250},
        "answer": {"type": "ellip2", "width": 300},
        "manual_feedback": {"type": "ellip2", "width": 150},
        "answer_status": {"type": "ellip1", "width": 90},
        "username": {"type": "ellip1", "width": 100},
    }

    def check_edit_permission(self, item):
        return g.user.is_admin() or g.user.username == item.username

    check_delete_permission = check_edit_permission

    @expose_api(description="反馈问答记录", url="/feedback/<chatlog_id>", methods=["POST"])
    def feedback(self, chatlog_id):
        log = db.session.query(ChatLog).filter_by(id=int(chatlog_id)).first()
        if not log:
            return make_response(jsonify({"status": 1, "message": "问答记录不存在"}), 404)
        if not (g.user.is_admin() or g.user.username == log.username):
            return make_response(jsonify({"status": 1, "message": "无权反馈该问答记录"}), 401)
        data = request.get_json(silent=True) or {}
        feedback_text = str(data.get('manual_feedback', '')).strip()
        if not feedback_text:
            return make_response(jsonify({"status": 1, "message": "反馈内容为空"}), 400)
        log.manual_feedback = feedback_text
        db.session.commit()
        return jsonify({
            "status": 0,
            "message": "success",
            "result": {"id": log.id, "manual_feedback": log.manual_feedback},
        })


appbuilder.add_api(ChatLog_ModelView_Api)
