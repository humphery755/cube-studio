"""推理服务 sidecar/JWT mixin（L63-11）：保存钩子、部署下发/清理、密钥查询与手动下发端点。

接线方式（集成者）：把 `InferenceSidecarMixin` 放到 `InferenceService_ModelView_Api` 继承链最前：
`class InferenceService_ModelView_Api(InferenceSidecarMixin, ..., InferenceService_ModelView_base, MyappModelRestApi)`；
FAB 经 dir(self) 收集 expose_api 路由；pre_add/pre_update 通过 super() 串联原 base 钩子。
部署/删除的接线点：
- `deploy()` 创建 deployment 后调用 `self._apply_sidecar_runtime(k8s_client, service, name=name)`；
- `delete_old_service()` 循环内对每个 name 调用 `delete_jwt_crds(k8s_client, name=name, namespace=namespace)`，
  或整体调用 `self._cleanup_sidecar_runtime(k8s_client, service_name, namespaces)`。
"""
import json

from flask import jsonify
from flask_appbuilder.baseviews import expose_api

from myapp import db, event_logger
from myapp.models.model_serving import InferenceService
from myapp.utils.inference_sidecar import (
    apply_jwt_crds,
    cleanup_jwt_crds_for_names,
    delete_jwt_crds,
    parse_sidecar,
    sync_jwt_state,
)


class InferenceSidecarMixin(object):

    # ---- FAB 保存钩子：先走原 base 逻辑（namespace/use_expand 等），再做 sidecar 规范化与密钥维护 ----
    def pre_add(self, item):
        super().pre_add(item)
        sync_jwt_state(item)

    def pre_update(self, item):
        super().pre_update(item)
        sync_jwt_state(item)

    # ---- deploy / delete 接线点（供 view_inferenceserving 调用） ----
    def _apply_sidecar_runtime(self, k8s_client, service, name=None):
        """部署后下发 sidecar 相关运行时资源：当前仅 jwt（Istio RequestAuthentication/AuthorizationPolicy）。"""
        if 'jwt' not in parse_sidecar(getattr(service, 'sidecar', '')):
            return []
        return apply_jwt_crds(k8s_client, service, name=name)

    def _cleanup_sidecar_runtime(self, k8s_client, service_name, namespace):
        """清理 prod/debug/test 三份服务名对应的 JWT CRD（对齐 delete_old_service 的名字列表）。"""
        return cleanup_jwt_crds_for_names(k8s_client, service_name, namespace)

    def _delete_sidecar_runtime_one(self, k8s_client, name, namespace):
        return delete_jwt_crds(k8s_client, name=name, namespace=namespace)

    # ---- API ----
    @event_logger.log_this
    @expose_api(description="获取推理服务 JWT 鉴权配置（公钥/issuer，创建者或管理员可见私钥）",
                url='/jwt/keys/<int:service_id>', methods=['GET'])
    def jwt_keys(self, service_id):
        service = db.session.query(InferenceService).filter_by(id=service_id).first()
        if not service:
            return jsonify({"result": "", "status": -1, "message": "服务不存在 id=%s" % service_id})
        if not self.check_edit_permission(service):
            return jsonify({"result": "", "status": -1, "message": "仅服务创建者或管理员可查看 JWT 密钥"})
        try:
            expand = json.loads(service.expand) if service.expand else {}
        except (TypeError, ValueError) as e:
            return jsonify({"result": "", "status": -1, "message": "服务 expand 不是合法 JSON：%s" % e})
        if not isinstance(expand, dict):
            return jsonify({"result": "", "status": -1, "message": "服务 expand 必须是 JSON 对象"})
        parts = parse_sidecar(service.sidecar)
        return jsonify({
            "result": {
                "service_id": service.id,
                "name": service.name,
                "issuer": service.name,
                "jwt_enabled": 'jwt' in parts,
                "sidecar": parts,
                "public_key": expand.get('public_key'),
                "private_key": expand.get('private_key'),
            },
            "status": 0,
            "message": "success",
        })

    @event_logger.log_this
    @expose_api(description="手动下发/刷新推理服务 JWT 鉴权 Istio CRD",
                url='/jwt/apply/<int:service_id>', methods=['POST'])
    def jwt_apply(self, service_id):
        service = db.session.query(InferenceService).filter_by(id=service_id).first()
        if not service:
            return jsonify({"result": "", "status": -1, "message": "服务不存在 id=%s" % service_id})
        if not self.check_edit_permission(service):
            return jsonify({"result": "", "status": -1, "message": "仅服务创建者或管理员可下发 JWT 鉴权"})
        if 'jwt' not in parse_sidecar(service.sidecar):
            return jsonify({"result": "", "status": -1, "message": "服务未开启 jwt sidecar"})
        from myapp.utils.py.py_k8s import K8s
        try:
            k8s_client = K8s(service.project.cluster.get('KUBECONFIG', ''))
            applied = self._apply_sidecar_runtime(k8s_client, service)
        except ValueError as e:
            return jsonify({"result": "", "status": -1, "message": str(e)})
        return jsonify({"result": {"applied": applied}, "status": 0, "message": "success"})
