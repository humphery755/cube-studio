"""TensorBoard 可视化（L48-11）。

选型说明：直接使用官方 TensorBoard 镜像（tensorflow/tensorboard，Apache-2.0）与 TensorBoard 本体，
平台只负责按 notebook/workflow 的用户日志目录拉起 Deployment/Service 并挂到 Istio 网关，
不自研训练曲线/日志可视化 UI。

日志目录只允许落在挂载给用户的 `/mnt/<username>` 之下（防越权读其他人/节点目录）。
"""
import re

from flask_babel import gettext as __

from myapp import conf
from myapp.utils.py.py_k8s import K8s

TB_PORT = 6006
DEFAULT_TB_IMAGE = 'tensorflow/tensorboard:latest'
TB_GATEWAY = 'kubeflow/kubeflow-gateway'
ISTIO_GROUP = 'networking.istio.io'
ISTIO_VERSION = 'v1alpha3'
ISTIO_PLURAL = 'virtualservices'

_NAME_RE = re.compile(r'^[a-z0-9]([-a-z0-9]{0,50}[a-z0-9])?$')


def _api_exception():
    from kubernetes.client.rest import ApiException
    return ApiException


def tensorboard_name(source_type, source_id):
    name = ('tensorboard-%s-%s' % (source_type, source_id)).lower()
    name = re.sub(r'[^a-z0-9-]', '-', name).strip('-')
    return name[:52].rstrip('-')


def validate_logdir(logdir, username):
    """校验日志目录必须位于 /mnt/<username>/ 下且无路径穿越。"""
    if not username:
        raise ValueError(__('缺少用户名，无法校验 TensorBoard 日志目录'))
    if not logdir or not isinstance(logdir, str):
        raise ValueError(__('TensorBoard 日志目录不能为空'))
    path = logdir.strip()
    if not path.startswith('/'):
        raise ValueError(__('TensorBoard 日志目录必须是绝对路径：%r') % logdir)
    segments = [seg for seg in path.split('/') if seg]
    if any(seg in ('.', '..') for seg in segments):
        raise ValueError(__('TensorBoard 日志目录不能包含 ./ 或 ../：%r') % logdir)
    base = '/mnt/%s' % username
    normalized = '/' + '/'.join(segments)
    if normalized != base and not normalized.startswith(base + '/'):
        raise ValueError(__('TensorBoard 日志目录必须位于用户工作目录 %s 下：%r') % (base, logdir))
    return normalized


def default_image():
    return conf.get('TENSORBOARD_IMAGE', DEFAULT_TB_IMAGE)


def _volume_mounts(volume_mount, username):
    # 复用 py_k8s 既有挂载解析（pvc/pvc-share/hostpath/nfs/...），避免重复实现
    return K8s.get_volume_mounts(volume_mount, username)


def build_tensorboard_deployment(name, namespace, logdir, username, image=None, port=TB_PORT,
                                 volume_mount='kubeflow-user-workspace(pvc):/mnt',
                                 node_selector='cpu=true', resource_cpu='1', resource_memory='2G',
                                 image_pull_policy=None, image_pull_secrets=None,
                                 labels=None, annotations=None, env=None, path_prefix=None):
    if not name or not _NAME_RE.match(name):
        raise ValueError(__('TensorBoard 名称不符合 k8s 规范：%r') % name)
    logdir = validate_logdir(logdir, username)
    labels = dict(labels or {'app': name, 'user': username, 'pod-type': 'tensorboard'})
    volumes, mounts = _volume_mounts(volume_mount, username)
    tb_env = [{'name': 'TZ', 'value': 'Asia/Shanghai'}]
    if env:
        if isinstance(env, dict):
            tb_env.extend({'name': str(k), 'value': str(v)} for k, v in env.items())
        else:
            for line in str(env).splitlines():
                if '=' in line:
                    key, value = line.split('=', 1)
                    tb_env.append({'name': key.strip(), 'value': value.strip()})
    args = ['--logdir=%s' % logdir, '--host=0.0.0.0', '--port=%s' % port]
    if path_prefix:
        args.append('--path_prefix=%s' % path_prefix)
    container = {
        'name': 'tensorboard',
        'image': image or default_image(),
        'imagePullPolicy': image_pull_policy or conf.get('IMAGE_PULL_POLICY', 'Always'),
        'command': ['tensorboard'],
        'args': args,
        'ports': [{'name': 'http', 'containerPort': int(port), 'protocol': 'TCP'}],
        'volumeMounts': mounts,
        'env': tb_env,
        'resources': {
            'requests': {'cpu': resource_cpu, 'memory': resource_memory},
            'limits': {'cpu': resource_cpu, 'memory': resource_memory},
        },
    }
    pod_spec = {
        'containers': [container],
        'volumes': volumes,
        'restartPolicy': 'Always',
    }
    if node_selector:
        node_selector_map = {}
        for item in re.split(r';|\n|\t', node_selector):
            item = item.strip()
            if item and '=' in item:
                key, value = item.split('=', 1)
                node_selector_map[key.strip()] = value.strip()
        if node_selector_map:
            pod_spec['nodeSelector'] = node_selector_map
    if image_pull_secrets:
        pod_spec['imagePullSecrets'] = [{'name': secret} for secret in image_pull_secrets]
    metadata = {'name': name, 'namespace': namespace, 'labels': labels}
    if annotations:
        metadata['annotations'] = annotations
    return {
        'apiVersion': 'apps/v1',
        'kind': 'Deployment',
        'metadata': metadata,
        'spec': {
            'replicas': 1,
            'selector': {'matchLabels': labels},
            'template': {
                'metadata': {'labels': labels, 'annotations': annotations or {}},
                'spec': pod_spec,
            },
        },
    }


def build_tensorboard_service(name, namespace, port=TB_PORT, labels=None):
    return {
        'apiVersion': 'v1',
        'kind': 'Service',
        'metadata': {'name': name, 'namespace': namespace, 'labels': dict(labels or {'app': name})},
        'spec': {
            'type': 'ClusterIP',
            'selector': dict(labels or {'app': name}),
            'ports': [{'name': 'http', 'port': int(port), 'targetPort': int(port), 'protocol': 'TCP'}],
        },
    }


def build_tensorboard_virtualservice(name, namespace, host, port=TB_PORT, gateway=None,
                                     path_prefix=None, timeout='3000s'):
    if not host:
        raise ValueError(__('TensorBoard 访问域名不能为空'))
    rule = {
        'route': [{
            'destination': {
                'host': '%s.%s.svc.cluster.local' % (name, namespace),
                'port': {'number': int(port)},
            },
        }],
        'timeout': timeout,
    }
    if path_prefix:
        rule['match'] = [{'uri': {'prefix': path_prefix.rstrip('/') + '/'}}]
    return {
        'apiVersion': '%s/%s' % (ISTIO_GROUP, ISTIO_VERSION),
        'kind': 'VirtualService',
        'metadata': {'name': name, 'namespace': namespace},
        'spec': {
            'gateways': [gateway or conf.get('TENSORBOARD_GATEWAY', TB_GATEWAY)],
            'hosts': [host],
            'http': [rule],
        },
    }


def tensorboard_host(name, service_domain):
    if not service_domain:
        raise ValueError(__('未配置 SERVICE_DOMAIN，无法生成 TensorBoard 域名'))
    domain = service_domain.strip().lstrip('*.').strip('.')
    return '%s.%s' % (name, domain)


def tensorboard_url(host, external_host=None, port=None):
    base = host
    if external_host:
        base = external_host.split('|')[-1].strip()
        if ':' not in base and port:
            base = '%s:%s' % (base, port)
    elif port:
        base = '%s:%s' % (host, port)
    return 'http://%s' % base


def apply_tensorboard(k8s_client, deployment, service, virtualservice=None):
    """创建/替换 TensorBoard Deployment + Service + VirtualService（幂等）。"""
    ApiException = _api_exception()
    namespace = deployment['metadata']['namespace']
    name = deployment['metadata']['name']
    # Deployment
    try:
        k8s_client.AppsV1Api.read_namespaced_deployment(name=name, namespace=namespace)
        k8s_client.AppsV1Api.replace_namespaced_deployment(name=name, namespace=namespace, body=deployment)
    except ApiException as e:
        if e.status != 404:
            raise
        k8s_client.AppsV1Api.create_namespaced_deployment(namespace=namespace, body=deployment)
    # Service
    try:
        k8s_client.v1.read_namespaced_service(name=name, namespace=namespace)
        k8s_client.v1.replace_namespaced_service(name=name, namespace=namespace, body=service)
    except ApiException as e:
        if e.status != 404:
            raise
        k8s_client.v1.create_namespaced_service(namespace=namespace, body=service)
    # VirtualService
    if virtualservice:
        api = k8s_client.CustomObjectsApi
        vs_name = virtualservice['metadata']['name']
        try:
            api.get_namespaced_custom_object(group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace,
                                             plural=ISTIO_PLURAL, name=vs_name)
            api.replace_namespaced_custom_object(group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace,
                                                 plural=ISTIO_PLURAL, name=vs_name, body=virtualservice)
        except ApiException as e:
            if e.status != 404:
                raise
            api.create_namespaced_custom_object(group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace,
                                                plural=ISTIO_PLURAL, body=virtualservice)
    return {'kind': 'TensorBoard', 'name': name, 'namespace': namespace}


def delete_tensorboard(k8s_client, name, namespace):
    """删除 TensorBoard 相关资源；404 视为已不存在，其他错误上抛。"""
    ApiException = _api_exception()
    deleted = []
    try:
        k8s_client.AppsV1Api.delete_namespaced_deployment(name=name, namespace=namespace)
        deleted.append('deployment')
    except ApiException as e:
        if e.status != 404:
            raise
    try:
        k8s_client.v1.delete_namespaced_service(name=name, namespace=namespace)
        deleted.append('service')
    except ApiException as e:
        if e.status != 404:
            raise
    try:
        k8s_client.CustomObjectsApi.delete_namespaced_custom_object(
            group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace, plural=ISTIO_PLURAL, name=name)
        deleted.append('virtualservice')
    except ApiException as e:
        if e.status != 404:
            raise
    return {'name': name, 'namespace': namespace, 'deleted': deleted}


def query_tensorboard_status(k8s_client, name, namespace):
    ApiException = _api_exception()
    try:
        deployment = k8s_client.AppsV1Api.read_namespaced_deployment(name=name, namespace=namespace)
    except ApiException as e:
        if e.status == 404:
            return {'name': name, 'namespace': namespace, 'exists': False, 'ready': False}
        raise
    status = deployment.status
    ready_replicas = getattr(status, 'ready_replicas', None) or 0
    replicas = getattr(status, 'replicas', None) or 0
    return {
        'name': name,
        'namespace': namespace,
        'exists': True,
        'ready': ready_replicas >= 1,
        'replicas': replicas,
        'ready_replicas': ready_replicas,
    }
