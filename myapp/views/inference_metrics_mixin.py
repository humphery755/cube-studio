"""推理服务指标 mixin（L62-1）：服务运行时指标查询 + 模型指标（metric.json/CSV）可视化。

接线方式（集成者）：把 `InferenceMetricsMixin` 加入 `InferenceService_ModelView_Api` 继承链
（放在 `InferenceService_ModelView_base` 之前），暴露：
- GET  /inferenceservice_modelview/api/metrics/<int:service_id>
- POST /inferenceservice_modelview/api/metrics/model
Prometheus 不可达属于系统错误（返回 502 显式错误，不伪造 0 指标）。
"""
from flask import jsonify, request
from flask_appbuilder.baseviews import expose_api

from myapp import db, event_logger
from myapp.models.model_serving import InferenceService
from myapp.utils.inference_metrics import (
    PrometheusQueryError,
    collect_service_metrics,
    parse_metric_content,
)


class InferenceMetricsMixin(object):

    @event_logger.log_this
    @expose_api(description="查询推理服务运行时指标（QPS/吞吐/p95 延迟/GPU 使用率）",
                url='/metrics/<int:service_id>', methods=['GET'])
    def inference_metrics(self, service_id):
        service = db.session.query(InferenceService).filter_by(id=service_id).first()
        if not service:
            return jsonify({"result": "", "status": -1, "message": "服务不存在 id=%s" % service_id}), 404
        if not self.check_edit_permission(service):
            return jsonify({"result": "", "status": -1, "message": "仅服务创建者或管理员可查看指标"}), 403
        try:
            metrics = collect_service_metrics(service)
        except PrometheusQueryError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)}), 502
        return jsonify({
            "result": {
                "service_id": service.id,
                "name": service.name,
                "namespace": service.namespace or service.project.service_namespace,
                "metrics": metrics,
            },
            "status": 0,
            "message": "success",
        })

    @event_logger.log_this
    @expose_api(description="模型指标可视化：metric.json / CSV → echart 渲染项",
                url='/metrics/model', methods=['POST'])
    def inference_model_metrics(self):
        body = request.get_json(silent=True) or {}
        content = body.get('content')
        if content is None:
            return jsonify({"result": "", "status": -1, "message": "缺少指标内容 content"}), 400
        metric_key = body.get('metric_key', '')
        title = body.get('title') or '模型指标'
        items = parse_metric_content(content, metric_key=metric_key, title=title)
        return jsonify({"result": {"items": items}, "status": 0, "message": "success"})
