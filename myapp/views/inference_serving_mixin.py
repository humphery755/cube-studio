"""推理服务扩展能力 mixin（批次 B1：M2 多版本回滚 / M3 定时伸缩容校验 / M1 在线测试透传代理）。

view_inferenceserving.py 已超千行上限，本批新逻辑外置本模块（先例：chat_media_mixin.py），
原始视图文件只保留最小接线（Api 类多继承本 mixin，FAB 经 dir(self) 收集 expose_api 路由）。
"""
import datetime
import json

import requests
from flask import request, jsonify, g
from flask_appbuilder.baseviews import expose_api
from flask_babel import gettext as __

from myapp import app, db, event_logger
from myapp.models.model_serving import InferenceService

conf = app.config


# 回滚产生的版本号：当天日期 + 递增序号，保证同一模型下不与存量版本冲突
def next_model_version(model_name):
    index = 1
    while True:
        model_version = datetime.datetime.now().strftime('v%Y.%m.%d.') + str(index)
        exists = db.session.query(InferenceService).filter_by(model_name=model_name, model_version=model_version).first()
        if not exists:
            return model_version
        index += 1


# 以历史版本完整配置生成新版本记录（镜像/模型/资源/env/端口/健康检查/域名全部沿用），仅版本号与名称指向新记录，不覆盖历史
def build_rollback_record(source):
    model_version = next_model_version(source.model_name)
    new_service = InferenceService(
        project_id=source.project_id,
        label=source.label,
        namespace=source.namespace,
        service_type=source.service_type,
        model_name=source.model_name,
        model_version=model_version,
        model_path=source.model_path,
        model_type=source.model_type,
        model_input=source.model_input,
        model_output=source.model_output,
        inference_config=source.inference_config,
        transformer=source.transformer,
        images=source.images,
        working_dir=source.working_dir,
        command=source.command,
        args=source.args,
        env=source.env,
        volume_mount=source.volume_mount,
        node_selector=source.node_selector,
        min_replicas=source.min_replicas,
        max_replicas=source.max_replicas,
        hpa=source.hpa,
        metrics=source.metrics,
        health=source.health,
        sidecar=source.sidecar,
        ports=source.ports,
        resource_memory=source.resource_memory,
        resource_cpu=source.resource_cpu,
        resource_gpu=source.resource_gpu,
        host=source.host,
        canary=source.canary,
        shadow=source.shadow,
        rate_limit=source.rate_limit,
        priority=source.priority,
        model_status='offline',
        expand='{}',
        deploy_time='',
        run_id='',
        run_time='',
        deploy_history='rollback from %s(id=%s) by %s %s' % (
            source.model_version, source.id, g.user.username,
            datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
    )
    new_service.name = (source.model_name.replace('/', '-').replace(':', '-').replace('.', '-').strip('-')
                        + "-" + model_version.replace('v', '').replace('.', ''))[:60]
    return new_service


class InferenceServiceMixin():

    @event_logger.log_this
    @expose_api(description="回滚到历史版本：以该历史版本完整配置重新部署并复用原域名，产生新版本记录不覆盖历史",
                url='/rollback/<version_id>', methods=['POST', 'GET'])
    def rollback(self, version_id):
        source = db.session.query(InferenceService).filter_by(id=version_id).first()
        if not source:
            return jsonify({"result": "", "status": -1, "message": __("历史版本不存在 id=%s") % version_id})
        if not self.check_edit_permission(source):
            return jsonify({"result": "", "status": -1, "message": __("仅服务创建者或管理员可回滚")})

        new_service = build_rollback_record(source)
        db.session.add(new_service)
        db.session.commit()

        # 生产语义部署新版本：同域名就绪后由 task.upgrade_service 自动下线当前版本（官方灰度替换语义）
        self.deploy(new_service.id, stag='prod')

        return jsonify({
            "result": {
                "id": new_service.id,
                "name": new_service.name,
                "model_name": new_service.model_name,
                "model_version": new_service.model_version,
                "rollback_from": {"id": source.id, "model_version": source.model_version},
            },
            "status": 0,
            "message": "success"
        })
