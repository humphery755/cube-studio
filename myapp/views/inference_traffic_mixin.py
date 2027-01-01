"""推理服务流量/增强 mixin（L63-2 非网关项）：plan 预览、host 校验、应用到集群。

接线方式（集成者）：把 `InferenceTrafficMixin` 加入 `InferenceService_ModelView_Api` 继承链
（放在 `InferenceService_ModelView_base` 之前，FAB 经 dir(self) 收集 expose_api）。
各远程调用失败显式上抛/返回错误，不静默降级。
"""
from flask import jsonify, request
from flask_appbuilder.baseviews import expose_api

from myapp import conf, db, event_logger
from myapp.models.model_serving import InferenceService
from myapp.utils.inference_traffic import (
    apply_deployment_strategy,
    apply_hpa,
    apply_priority_class,
    apply_virtual_service,
    build_traffic_plan,
    validate_host,
    host_matches_wildcard,
)


class InferenceTrafficMixin(object):

    def _traffic_service(self, service_id):
        service = db.session.query(InferenceService).filter_by(id=service_id).first()
        if not service:
            return None, jsonify({"result": "", "status": -1, "message": "服务不存在 id=%s" % service_id}), 404
        if not self.check_edit_permission(service):
            return None, jsonify({"result": "", "status": -1, "message": "仅服务创建者或管理员可操作"}), 403
        return service, None, None

    @event_logger.log_this
    @expose_api(description="推理服务分流/复制/优先级/HPA/滚动发布/配置挂载计划预览",
                url='/traffic/plan/<int:service_id>', methods=['GET', 'POST'])
    def traffic_plan(self, service_id):
        service, error, status = self._traffic_service(service_id)
        if error:
            return error, status
        body = request.get_json(silent=True) or {}
        host = body.get('host') or request.args.get('host')
        domain = body.get('service_domain') or request.args.get('service_domain')
        try:
            plan = build_traffic_plan(service, host=host, service_domain=domain)
        except ValueError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)}), 400
        return jsonify({"result": plan, "status": 0, "message": "success"})

    @event_logger.log_this
    @expose_api(description="校验推理服务 host 是否匹配集群泛域名",
                url='/traffic/host/validate', methods=['POST'])
    def traffic_validate_host(self):
        body = request.get_json(silent=True) or {}
        host = body.get('host', '')
        domain = body.get('service_domain', '')
        strict_suffix = bool(body.get('strict_suffix', False))
        service_id = body.get('service_id')
        if service_id:
            service = db.session.query(InferenceService).filter_by(id=service_id).first()
            if not service:
                return jsonify({"result": "", "status": -1, "message": "服务不存在 id=%s" % service_id}), 404
            if not self.check_edit_permission(service):
                return jsonify({"result": "", "status": -1, "message": "仅服务创建者或管理员可操作"}), 403
            if not domain:
                project = getattr(service, 'project', None)
                cluster = getattr(project, 'cluster', {}) if project else {}
                domain = cluster.get('SERVICE_DOMAIN', '') or conf.get('SERVICE_DOMAIN', '')
        try:
            normalized = validate_host(host, domain, strict_suffix=strict_suffix)
        except ValueError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)}), 400
        return jsonify({
            "result": {
                "host": normalized,
                "matches_wildcard": host_matches_wildcard(normalized, domain) if domain else False,
            },
            "status": 0,
            "message": "success",
        })

    @event_logger.log_this
    @expose_api(description="将推理服务流量/增强配置下发到 k8s/Istio（VS/HPA/PriorityClass/滚动策略）",
                url='/traffic/apply/<int:service_id>', methods=['POST'])
    def traffic_apply(self, service_id):
        service, error, status = self._traffic_service(service_id)
        if error:
            return error, status
        try:
            plan = build_traffic_plan(service)
        except ValueError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)}), 400
        from myapp.utils.py.py_k8s import K8s
        try:
            k8s_client = K8s(service.project.cluster.get('KUBECONFIG', ''))
            applied = []
            if plan['virtual_service']:
                applied.append(apply_virtual_service(k8s_client, plan['virtual_service']))
            if plan['hpa']:
                applied.append(apply_hpa(k8s_client, plan['hpa']))
            applied.append(apply_priority_class(k8s_client, plan['priority_class']))
            if plan['deployment_strategy']:
                applied.append(apply_deployment_strategy(
                    k8s_client, plan['service']['namespace'], service.name, plan['deployment_strategy']))
        except ValueError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)}), 400
        return jsonify({"result": {"applied": applied, "plan": plan}, "status": 0, "message": "success"})
