"""任务模板下游推荐端点 mixin（WP-J3：DOC-20）。

接入方式：集成者让 Job_Template_ModelView_Api（route_base=/job_template_modelview/api）
多继承本 mixin，即注册：
    GET /job_template_modelview/api/recommend/<string:job_template_name>?limit=5
返回 {'status': 0, 'message': 'success', 'result': [{'name','score','cooccurrence','static'}]}。
"""
from flask import request
from flask_appbuilder.baseviews import expose_api

from myapp.utils.job_template_recommend import recommend_next


class JobTemplateRecommendMixin:
    @expose_api(description='任务模板下游推荐（共现频率 + 静态 rec_job_template）',
                url='/recommend/<string:job_template_name>', methods=['GET'])
    def recommend_job_template(self, job_template_name):
        raw_limit = request.args.get('limit', '5')
        try:
            limit = int(raw_limit)
            if limit <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return self.response(400, status=1, message='limit 必须为正整数: %r' % (raw_limit,))
        try:
            result = recommend_next(job_template_name, limit=limit)
        except ValueError as e:
            return self.response(400, status=1, message=str(e))
        return self.response(200, status=0, message='success', result=result)
