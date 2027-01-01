"""AIHub 应用部署：K8s Deployment + Service + Istio VirtualService。

选型说明：复用平台既有 k8s 部署链路（与 view_inferenceserving 同款），不引入 KServe / BentoML / MLflow Serving——
AIHub 应用是自带 app.py（推理函数/Web 界面/异步 Celery 队列）的任意 Python 服务，平台已有多集群 k8s 调度、
镜像凭据、资源组与 Istio 网关链路；KServe 需 Knative/CRD 与自家 ServingRuntime 镜像，BentoML 需 Bento 打包产线，
MLflow Serving 仅服务 MLflow 模型 flavor，均不适配「应用自带代码」的形态。
"""
import json
import re

from myapp import conf
from myapp.utils import core

_APP_NAME_RE = re.compile(r'^[a-z0-9]([-a-z0-9]{0,52}[a-z0-9])?$')
ISTIO_GROUP = 'networking.istio.io'
ISTIO_VERSION = 'v1alpha3'
ISTIO_PLURAL = 'virtualservices'
DEFAULT_PORT = 80


def deploy_namespace():
    return conf.get('AIHUB_NAMESPACE', 'aihub')


def default_cluster():
    all_clusters = conf.get('CLUSTERS', {})
    env = conf.get('ENVIRONMENT')
    cluster = all_clusters.get(env)
    if not cluster:
        raise RuntimeError('未找到默认集群配置 CLUSTERS[%s]，无法部署 AIHub 应用' % env)
    return cluster


def k8s_client_for(cluster):
    from myapp.utils.py.py_k8s import K8s
    return K8s(cluster.get('KUBECONFIG', ''))


def validate_app_name(name):
    if not name or not _APP_NAME_RE.match(name):
        raise ValueError('AIHub 应用名不符合 k8s 命名规范（小写字母/数字/中划线，最长 54）: %r' % name)


def _inference_cfg(aihub):
    try:
        value = json.loads(aihub.inference) if aihub.inference else {}
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        raise ValueError('AIHub 应用 %s 的 inference 配置不是合法 JSON' % aihub.name)


def _pretrained_path(aihub):
    raw = (aihub.pre_train_model or '').strip()
    if not raw:
        return ''
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    if isinstance(value, dict):
        return str(value.get('path', '') or value.get('model_path', '') or '')
    if isinstance(value, str):
        return value
    return ''


def build_app_env(aihub, user):
    """容器环境变量：app 名、资源量、预训练/微调模型路径、异步推理 Redis、自定义 env。"""
    inference = _inference_cfg(aihub)
    gpu_num, _, _ = core.get_gpu(str(inference.get('resource_gpu', '0') or '0'))
    lines = [
        'APPNAME=%s' % aihub.name,
        'PYTHONUNBUFFERED=1',
        'TZ=Asia/Shanghai',
        'RESOURCE_GPU=%s' % gpu_num,
        'RESOURCE_CPU=%s' % inference.get('resource_cpu', '2'),
        'RESOURCE_MEMORY=%s' % inference.get('resource_memory', '4G'),
    ]
    model_path = _pretrained_path(aihub)
    if model_path:
        lines.append('MODEL_PATH=%s' % model_path)
    redis_url = (conf.get('AIHUB_REDIS_URL') or '').strip()
    if redis_url:
        lines.append('REDIS_URL=%s' % redis_url)
    extra = inference.get('env', '')
    if isinstance(extra, dict):
        extra = '\n'.join('%s=%s' % (k, v) for k, v in extra.items())
    for line in str(extra or '').splitlines():
        line = line.strip()
        if line and '=' in line:
            lines.append(line)
    return '\n'.join(lines)


def create_path_virtualservice(k8s_client, namespace, name, service_name, prefixes, port=DEFAULT_PORT):
    """在平台网关上按路径前缀路由 /aihub/<name> 与 /gradio/aihub/<name>/ 到应用 Service。"""
    body = {
        'apiVersion': '%s/%s' % (ISTIO_GROUP, ISTIO_VERSION),
        'kind': 'VirtualService',
        'metadata': {'name': name + '-path', 'namespace': namespace},
        'spec': {
            'gateways': [conf.get('AIHUB_GATEWAY', 'kubeflow/kubeflow-gateway')],
            'hosts': [conf.get('AIHUB_GATEWAY_HOSTS', '*')],
            'http': [
                {
                    'match': [{'uri': {'prefix': prefix}}],
                    'route': [{
                        'destination': {
                            'host': '%s.%s.svc.cluster.local' % (service_name, namespace),
                            'port': {'number': int(port)},
                        },
                    }],
                    'timeout': conf.get('AIHUB_ROUTE_TIMEOUT', '3000s'),
                }
                for prefix in prefixes
            ],
        },
    }
    k8s_client.create_crd(group=ISTIO_GROUP, version=ISTIO_VERSION, plural=ISTIO_PLURAL,
                          namespace=namespace, body=body)


def deploy_aihub(aihub, user):
    """部署 aihub 应用：Deployment + Service + 域名 VirtualService + 路径前缀 VirtualService。"""
    validate_app_name(aihub.name)
    image = (aihub.images or '').strip()
    if not image or image == 'xx':
        raise ValueError('AIHub 应用 %s 未配置可用镜像（images=%r），无法部署' % (aihub.name, aihub.images))

    cluster = default_cluster()
    namespace = deploy_namespace()
    k8s_client = k8s_client_for(cluster)
    inference = _inference_cfg(aihub)
    gpu_num, _, _ = core.get_gpu(str(inference.get('resource_gpu', '0') or '0'))
    labels = {'app': aihub.name, 'user': user.username, 'pod-type': 'aihub'}
    host = '%s.%s' % (aihub.name, cluster.get('SERVICE_DOMAIN', conf.get('SERVICE_DOMAIN', '')))
    volume_mount = inference.get('volume_mount', 'kubeflow-user-workspace(pvc):/mnt')
    node_selector = inference.get('node_selector', '')

    k8s_client.create_deployment(
        namespace=namespace,
        name=aihub.name,
        replicas=1,
        labels=labels,
        annotations={'project': namespace},
        command=['bash', '-c', 'python app.py web'],
        args=None,
        volume_mount=volume_mount,
        working_dir=inference.get('working_dir', ''),
        node_selector=node_selector,
        resource_memory=inference.get('resource_memory', '4G'),
        resource_cpu=inference.get('resource_cpu', '2'),
        resource_gpu=str(gpu_num),
        image_pull_policy=conf.get('IMAGE_PULL_POLICY', 'Always'),
        image_pull_secrets=conf.get('HUBSECRET', []),
        image=image,
        hostAliases=conf.get('HOSTALIASES', ''),
        env=build_app_env(aihub, user),
        privileged=False,
        accounts=None,
        username=user.username,
        ports=[DEFAULT_PORT],
    )
    k8s_client.create_service(
        namespace=namespace,
        name=aihub.name,
        username=user.username,
        ports=[DEFAULT_PORT],
        annotations={},
        selector=labels,
        disable_load_balancer=True,
    )
    if host and not core.checkip(host):
        k8s_client.create_istio_ingress(
            namespace=namespace, name=aihub.name, host=host, ports=[str(DEFAULT_PORT)])
    create_path_virtualservice(
        k8s_client, namespace, aihub.name, aihub.name,
        ['/aihub/%s' % aihub.name, '/gradio/aihub/%s/' % aihub.name], port=DEFAULT_PORT)
    return {'namespace': namespace, 'name': aihub.name, 'host': host}


def uninstall_aihub(aihub):
    """卸载 aihub 应用：删除 Deployment/Service/VirtualService（域名 + 路径前缀）。"""
    validate_app_name(aihub.name)
    cluster = default_cluster()
    namespace = deploy_namespace()
    k8s_client = k8s_client_for(cluster)
    k8s_client.delete_deployment(namespace=namespace, name=aihub.name)
    k8s_client.delete_service(namespace=namespace, name=aihub.name)
    k8s_client.delete_istio_ingress(namespace=namespace, name=aihub.name)
    k8s_client.delete_crd(group=ISTIO_GROUP, version=ISTIO_VERSION, plural=ISTIO_PLURAL,
                          namespace=namespace, name=aihub.name + '-path')
    return {'namespace': namespace, 'name': aihub.name}
