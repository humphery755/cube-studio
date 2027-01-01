"""ETL 内置引擎（data_analysis / etl）的 K8s 提交工具。

提交链路（对齐官方文档《数据分析运行镜像与算子开发》）：
1. 把 pipeline.dag_json + pipeline.config 写入 ConfigMap（dag.json / pipeline_config.json）；
2. 创建 K8s Job：ConfigMap 只读挂载到 /etc/dag/，hostPath 挂载到 /pipeline_results/；
3. 容器启动命令 python /app/runner.py /etc/dag/dag.json（etl 引擎为 /app/etl_runner.py）。

K8s 调用除 404（删除幂等）/409（创建幂等）外显式上抛，不静默降级。
"""
import datetime
import json
import os
import re
import uuid

from kubernetes import client
from kubernetes.client.rest import ApiException

from myapp import conf

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/data-analysis-runner:20270101'
DEFAULT_RESULTS_HOST_PATH = '/data/k8s/kubeflow/pipeline/pipeline_results'
DEFAULT_POD_TYPE = 'data-analysis'
DEFAULT_NAMESPACE = 'pipeline'
DEFAULT_COMMAND = ['python', '/app/runner.py', '/etc/dag/dag.json']
_NAME_INVALID = re.compile(r'[^a-z0-9-]+')


def image():
    value = conf.get('DATA_ANALYSIS_IMAGE') or os.getenv('DATA_ANALYSIS_IMAGE') or DEFAULT_IMAGE
    value = str(value).strip()
    if not value:
        raise ValueError('DATA_ANALYSIS_IMAGE 未配置')
    return value


def namespace():
    value = (conf.get('DATA_ANALYSIS_NAMESPACE') or conf.get('PIPELINE_NAMESPACE')
             or DEFAULT_NAMESPACE)
    return str(value).strip()


def results_host_path():
    return str(conf.get('DATA_ANALYSIS_RESULTS_HOST_PATH') or DEFAULT_RESULTS_HOST_PATH).strip()


def job_name(pipeline_id, run_id):
    raw = 'data-analysis-%s-%s' % (pipeline_id, run_id)
    name = _NAME_INVALID.sub('-', str(raw).lower()).strip('-')
    if len(name) > 63:
        name = name[:63].rstrip('-')
    if not name:
        raise ValueError('无法生成合法 Job 名称: pipeline_id=%r run_id=%r' % (pipeline_id, run_id))
    return name


def configmap_name(pipeline_id, run_id):
    return job_name(pipeline_id, run_id)[:56].rstrip('-') + '-dag'


def _parse_json_object(raw, field, pipeline_name):
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError('etl_pipeline %s 的 %s 不是合法 JSON: %s' % (pipeline_name, field, exc))
    if not isinstance(value, dict):
        raise ValueError('etl_pipeline %s 的 %s 必须为 JSON 对象' % (pipeline_name, field))
    return value


def build_configmap_data(pipeline):
    """校验并组装 ConfigMap 数据：dag.json + pipeline_config.json。"""
    dag = _parse_json_object(getattr(pipeline, 'dag_json', ''), 'dag_json', pipeline.name)
    if not dag:
        raise ValueError('etl_pipeline %s 的 dag_json 无任务节点，无可提交内容' % pipeline.name)
    for node_name, node in dag.items():
        if not isinstance(node, dict):
            raise ValueError('节点 %s 结构不是对象' % node_name)
        upstream = node.get('upstream') or []
        if not isinstance(upstream, list):
            raise ValueError('节点 %s 的 upstream 不是数组' % node_name)
        missing = [item for item in upstream if item not in dag]
        if missing:
            raise ValueError('节点 %s 的上游不存在: %s' % (node_name, ','.join(missing)))
    config = _parse_json_object(getattr(pipeline, 'config', ''), 'config', pipeline.name)
    raw_dag = getattr(pipeline, 'dag_json', '')
    raw_config = getattr(pipeline, 'config', '')
    dag_text = raw_dag if isinstance(raw_dag, str) and raw_dag.strip() else json.dumps(
        dag, ensure_ascii=False, indent=2)
    config_text = raw_config if isinstance(raw_config, str) and raw_config.strip() else json.dumps(
        config, ensure_ascii=False, indent=2)
    return {'dag.json': dag_text, 'pipeline_config.json': config_text}


def _cluster(pipeline):
    project = getattr(pipeline, 'project', None)
    if project is None:
        return {}
    return getattr(project, 'cluster', {}) or {}


def _clients(pipeline):
    """返回 (CoreV1Api, BatchV1Api)；独立成函数便于单测 mock。"""
    from myapp.utils.py.py_k8s import K8s
    k8s = K8s(_cluster(pipeline).get('KUBECONFIG', ''))
    return k8s.v1, client.BatchV1Api(k8s.v1.api_client)


def _creator_username(pipeline, username=None):
    if username:
        return str(username)
    creator = getattr(pipeline, 'created_by', None)
    if creator is not None:
        return str(getattr(creator, 'username', '') or '')
    return ''


def _project_name(pipeline):
    project = getattr(pipeline, 'project', None)
    if project is None:
        return ''
    return str(getattr(project, 'name', '') or '')


def _labels(name, pipeline, run_id, pod_type, username):
    labels = {
        'app': name,
        'pod-type': pod_type,
        'pipeline-id': str(pipeline.id),
        'run-id': str(run_id),
    }
    if username:
        labels['user'] = username
    return labels


def _build_job_body(pipeline, name, cm_name, ns, labels, image_name, pod_type,
                    run_id, creator, project_name, now_ts, command, extra_env):
    env = [
        {'name': 'PIPELINE_ID', 'value': str(pipeline.id)},
        {'name': 'PIPELINE_NAME', 'value': str(pipeline.name or '')},
        {'name': 'RUN_ID', 'value': str(run_id)},
        {'name': 'CREATOR', 'value': creator},
        {'name': 'PROJECT_NAME', 'value': project_name},
        {'name': 'NOW_TS', 'value': str(now_ts)},
    ]
    for key, value in (extra_env or {}).items():
        env.append({'name': str(key), 'value': str(value)})
    container = {
        'name': pod_type.replace('_', '-'),
        'image': image_name,
        'imagePullPolicy': conf.get('IMAGE_PULL_POLICY', 'IfNotPresent'),
        'command': list(command or DEFAULT_COMMAND),
        'env': env,
        'volumeMounts': [
            {'name': 'dag-config', 'mountPath': '/etc/dag', 'readOnly': True},
            {'name': 'pipeline-results', 'mountPath': '/pipeline_results'},
        ],
        'resources': {
            'requests': {
                'cpu': str(conf.get('DATA_ANALYSIS_CPU', '1')),
                'memory': str(conf.get('DATA_ANALYSIS_MEMORY', '2Gi')),
            },
        },
    }
    pod_spec = {
        'restartPolicy': 'Never',
        'containers': [container],
        'volumes': [
            {'name': 'dag-config', 'configMap': {'name': cm_name}},
            {'name': 'pipeline-results',
             'hostPath': {'path': results_host_path(), 'type': 'DirectoryOrCreate'}},
        ],
    }
    pull_secrets = conf.get('HUBSECRET') or []
    if pull_secrets:
        pod_spec['imagePullSecrets'] = [{'name': str(secret)} for secret in pull_secrets]
    spec = {
        'backoffLimit': int(conf.get('DATA_ANALYSIS_BACKOFF_LIMIT', 0)),
        'template': {
            'metadata': {'labels': dict(labels)},
            'spec': pod_spec,
        },
    }
    ttl = conf.get('DATA_ANALYSIS_TTL_SECONDS')
    if ttl not in (None, ''):
        spec['ttlSecondsAfterFinished'] = int(ttl)
    return {
        'apiVersion': 'batch/v1',
        'kind': 'Job',
        'metadata': {'name': name, 'namespace': ns, 'labels': dict(labels)},
        'spec': spec,
    }


def _apply_configmap(core_v1, ns, cm_name, body):
    try:
        core_v1.create_namespaced_config_map(namespace=ns, body=body)
    except ApiException as exc:
        if exc.status != 409:
            raise
        core_v1.replace_namespaced_config_map(name=cm_name, namespace=ns, body=body)


def submit(pipeline, run_id=None, pod_type=DEFAULT_POD_TYPE, username=None,
           now_ts=None, command=None, extra_env=None):
    """提交任务流为 K8s Job，返回 {namespace, job_name, configmap_name, run_id, image}。"""
    data = build_configmap_data(pipeline)
    run_id = str(run_id or uuid.uuid4().hex[:8])
    name = job_name(pipeline.id, run_id)
    cm_name = configmap_name(pipeline.id, run_id)
    ns = namespace()
    image_name = image()
    creator = _creator_username(pipeline, username)
    project_name = _project_name(pipeline)
    if now_ts is None:
        now_ts = int(datetime.datetime.now().timestamp())
    labels = _labels(name, pipeline, run_id, pod_type, creator)
    core_v1, batch_v1 = _clients(pipeline)
    configmap_body = {
        'apiVersion': 'v1',
        'kind': 'ConfigMap',
        'metadata': {'name': cm_name, 'namespace': ns, 'labels': dict(labels)},
        'data': data,
    }
    job_body = _build_job_body(
        pipeline, name, cm_name, ns, labels, image_name, pod_type,
        run_id, creator, project_name, now_ts, command, extra_env)
    _apply_configmap(core_v1, ns, cm_name, configmap_body)
    try:
        batch_v1.create_namespaced_job(namespace=ns, body=job_body)
    except ApiException as exc:
        if exc.status == 409:
            pass
        else:
            try:
                core_v1.delete_namespaced_config_map(name=cm_name, namespace=ns)
            except ApiException as cleanup_exc:
                if cleanup_exc.status != 404:
                    exc.add_note('清理 ConfigMap %s 失败: %s' % (cm_name, cleanup_exc))
            raise
    return {
        'namespace': ns,
        'job_name': name,
        'configmap_name': cm_name,
        'run_id': run_id,
        'image': image_name,
    }


def _items(response):
    if hasattr(response, 'items'):
        return response.items or []
    if isinstance(response, dict):
        return response.get('items') or []
    raise TypeError('K8s 列表响应结构异常: %r' % type(response).__name__)


def _name_of(item):
    if isinstance(item, dict):
        return (item.get('metadata') or {}).get('name', '')
    return getattr(getattr(item, 'metadata', None), 'name', '')


def _run_id_of(item):
    if isinstance(item, dict):
        return ((item.get('metadata') or {}).get('labels') or {}).get('run-id', '')
    metadata = getattr(item, 'metadata', None)
    labels = getattr(metadata, 'labels', None) or {}
    return labels.get('run-id', '')


def _delete_ignore_404(func, **kwargs):
    try:
        func(**kwargs)
    except ApiException as exc:
        if exc.status != 404:
            raise


def delete(pipeline, pod_type=DEFAULT_POD_TYPE, run_id=None):
    """删除该任务流（或指定 run_id）的全部 Job 与 ConfigMap；404 视为已删除。"""
    ns = namespace()
    selector = 'pipeline-id=%s,pod-type=%s' % (pipeline.id, pod_type)
    core_v1, batch_v1 = _clients(pipeline)
    deleted_jobs = []
    deleted_configmaps = []
    jobs_response = batch_v1.list_namespaced_job(namespace=ns, label_selector=selector)
    for item in _items(jobs_response):
        if run_id and _run_id_of(item) != str(run_id):
            continue
        job_label = _name_of(item)
        _delete_ignore_404(batch_v1.delete_namespaced_job, name=job_label,
                           namespace=ns, propagation_policy='Background')
        deleted_jobs.append(job_label)
    cm_response = core_v1.list_namespaced_config_map(namespace=ns, label_selector=selector)
    for item in _items(cm_response):
        if run_id and _run_id_of(item) != str(run_id):
            continue
        cm_label = _name_of(item)
        _delete_ignore_404(core_v1.delete_namespaced_config_map, name=cm_label, namespace=ns)
        deleted_configmaps.append(cm_label)
    return {
        'namespace': ns,
        'deleted_jobs': deleted_jobs,
        'deleted_configmaps': deleted_configmaps,
    }
