"""推理服务扩展能力 mixin（批次 B1：M2 多版本回滚 / M3 定时伸缩容校验 / M1 在线测试透传代理）。

view_inferenceserving.py 已超千行上限，本批新逻辑外置本模块（先例：chat_media_mixin.py），
原始视图文件只保留最小接线（Api 类多继承本 mixin，FAB 经 dir(self) 收集 expose_api 路由）。
"""
import datetime
import json
import re
import time

import requests
from flask import request, jsonify, g, Response
from flask_appbuilder.baseviews import expose_api
from flask_babel import gettext as __
from wtforms.validators import ValidationError

from myapp import app, db, event_logger
from myapp.models.model_serving import InferenceService

conf = app.config

# OpenAI 兼容 /v1/chat/completions 的 chat 类推理服务类型（参数表单渲染用）
CHAT_SERVICE_TYPES = {"vllm", "vllm-distributed", "ollama", "triton-llm", "mindie", "mindie-distributed"}

_TIME_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')


# cronhpa 规则解析与命中判定（M3 定时伸缩容）
# 格式: [{"start":"08:00","end":"20:00","replicas":3}]，区间为半开 [start,end)，支持跨天(如 20:00~08:00)
def parse_cronhpa(cronhpa_str):
    if not cronhpa_str or not cronhpa_str.strip():
        return []
    try:
        data = json.loads(cronhpa_str)
    except ValueError as e:
        raise ValueError(__('cronhpa 必须是合法 JSON 数组，当前解析失败：%s') % e)
    if not isinstance(data, list):
        raise ValueError(__('cronhpa 必须是 JSON 数组，示例：[{"start":"08:00","end":"20:00","replicas":3}]'))
    rules = []
    for index, rule in enumerate(data):
        if not isinstance(rule, dict):
            raise ValueError(__('cronhpa 第 %s 条规则必须是对象') % (index + 1))
        start, end, replicas = rule.get('start'), rule.get('end'), rule.get('replicas')
        for name, value in (('start', start), ('end', end)):
            if not isinstance(value, str) or not _TIME_RE.match(value):
                raise ValueError(__('cronhpa 第 %s 条规则 %s 时间格式非法，应为 HH:MM：%r') % (index + 1, name, value))
        if not isinstance(replicas, int) or isinstance(replicas, bool) or replicas < 0:
            raise ValueError(__('cronhpa 第 %s 条规则 replicas 必须是非负整数，当前：%r') % (index + 1, replicas))
        rules.append({'start': start, 'end': end, 'replicas': replicas})
    return rules


def _to_minutes(hm):
    hh, mm = hm.split(':')
    return int(hh) * 60 + int(mm)


def cronhpa_replicas_at(now_hm, rules):
    """返回当前时间命中的区间副本数；无命中返回 None（维持现状不调整）"""
    now_min = _to_minutes(now_hm)
    for rule in rules:
        s, e = _to_minutes(rule['start']), _to_minutes(rule['end'])
        if s <= e:
            hit = s <= now_min < e
        else:  # 跨天区间 [s, 24h) ∪ [0h, e)
            hit = now_min >= s or now_min < e
        if hit:
            return rule['replicas']
    return None


def cronhpa_form_validator(form, field):
    """WTForms 校验器：cronhpa 保存时校验 JSON schema（替代旧 Regexp('^[0-9~:,]$')）"""
    try:
        parse_cronhpa(field.data or '')
    except ValueError as e:
        raise ValidationError(str(e))


def validate_inference_scaling(item):
    """保存校验：cronhpa JSON schema 合法 + hpa/cronhpa 互斥（防双写振荡）。
    非法格式显式抛错，不静默落库。"""
    if item.cronhpa:
        parse_cronhpa(item.cronhpa)
    if item.cronhpa and item.hpa:
        raise ValueError(__('弹性伸缩 hpa 与定时伸缩 cronhpa 互斥，请只配置其一（双写 replicas 会振荡）'))


def cronhpa_scan(dbsession, now_hm):
    """扫描 cronhpa 非空的运行中推理服务，按当前时间命中的区间调整 Deployment 副本数（供 beat task.cronhpa 每 5 分钟调用）。"""
    import logging
    services = dbsession.query(InferenceService).filter(
        InferenceService.cronhpa.isnot(None),
        InferenceService.cronhpa != '',
        InferenceService.model_status == 'online'
    ).all()
    for service in services:
        try:
            rules = parse_cronhpa(service.cronhpa)
        except ValueError as e:
            # 保存入口已校验，此处兜住历史脏数据：记日志跳过，不中断整批扫描
            logging.error('cronhpa 解析失败 service %s: %s', service.id, e)
            continue
        replicas = cronhpa_replicas_at(now_hm, rules)
        if replicas is None:
            continue
        from myapp.utils.py.py_k8s import K8s
        k8s_client = K8s(service.project.cluster.get('KUBECONFIG', ''))
        namespace = service.project.service_namespace
        k8s_client.scale_deployment(namespace=namespace, name=service.name, replicas=replicas)
        logging.info('cronhpa 调整 %s/%s replicas -> %s', namespace, service.name, replicas)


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

    # M1 在线测试：后端透传代理（服务端转发到集群内服务地址，规避浏览器 CORS 与跨域 cookie）
    @event_logger.log_this
    @expose_api(description="推理服务在线测试透传代理", url='/test/proxy', methods=['POST'])
    def inference_test_proxy(self):
        data = request.get_json(silent=True) or {}
        service_id = data.get('service_id')
        if not service_id:
            return jsonify({"status": -1, "message": __("缺少 service_id")})
        service = db.session.query(InferenceService).filter_by(id=service_id).first()
        if not service:
            return jsonify({"status": -1, "message": __("推理服务不存在 id=%s") % service_id})
        if not self.check_edit_permission(service):
            return jsonify({"status": -1, "message": __("仅服务创建者或管理员可在线测试")})
        if service.model_status != 'online':
            return jsonify({"status": -1, "message": __("服务未上线(model_status=%s)，请先部署后再在线测试") % service.model_status})

        path = (data.get('path') or '/v1/chat/completions').strip()
        if not path.startswith('/'):
            path = '/' + path
        method = (data.get('method') or 'POST').upper()
        if method not in ('GET', 'POST', 'PUT', 'DELETE'):
            return jsonify({"status": -1, "message": __("不支持的请求方法 %s") % method})
        body = data.get('body') or {}
        stream = bool(data.get('stream'))

        port = (service.ports or '80').replace('，', ',').split(',')[0].strip()
        namespace = service.namespace or service.project.service_namespace
        url = 'http://%s.%s.svc.cluster.local:%s%s' % (service.name, namespace, port, path)

        if stream:
            # 流式（SSE）：逐行透传上游响应
            def generate():
                with requests.post(url, json=body, stream=True, timeout=(5, 300)) as upstream:
                    if upstream.status_code >= 400:
                        yield "data: %s\n\n" % json.dumps({"proxy_error": "上游返回 %s" % upstream.status_code, "text": upstream.text})
                        return
                    for chunk in upstream.iter_content(chunk_size=None):
                        if chunk:
                            yield chunk

            return Response(generate(), content_type='text/event-stream')

        begin = time.time()
        try:
            upstream = requests.request(
                method, url,
                json=body if method in ('POST', 'PUT') and isinstance(body, dict) and body else None,
                params=body if method == 'GET' and isinstance(body, dict) and body else None,
                timeout=(5, 120)
            )
        except requests.RequestException as e:
            return jsonify({"status": -1, "message": __("上游请求失败：%s") % e})
        elapsed_ms = int((time.time() - begin) * 1000)
        return jsonify({
            "status": 0,
            "result": {"http_status": upstream.status_code, "elapsed_ms": elapsed_ms, "text": upstream.text}
        })
