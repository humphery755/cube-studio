"""推理服务增强（L63-2 非网关项）：分流/复制/优先级/弹性伸缩/滚动发布/禁用LB/泛域名/配置挂载。

选型说明（成熟开源软件优先）：
- 流量分流/header 路由/流量镜像 → Istio 官方 `networking.istio.io/v1alpha3` VirtualService，不自造代理；
- 弹性伸缩 → k8s 官方 `autoscaling/v2` HPA（自定义指标 GPU/Prometheus 由 Prometheus Adapter 提供），
  沿用既有裁决：hpa 与 cronhpa 互斥（双写 replicas 会振荡）；
- 优先级 → k8s 官方 `scheduling.k8s.io/v1` PriorityClass，通过 Deployment priorityClassName 生效；
- 配置挂载 → k8s ConfigMap；
- 单 Pod 滚动 && 禁用 Service LB → Deployment strategy 与 Service clusterIP=None（headless）。

本模块均为纯函数生成 k8s/Istio 对象（无网络/无集群副作用），应用与接口在
`myapp/views/inference_traffic_mixin.py`；非法输入显式 ValueError，不静默降级。
"""
import ipaddress
import json
import re

from flask_babel import gettext as __

from myapp import conf

ISTIO_GROUP = 'networking.istio.io'
ISTIO_VERSION = 'v1alpha3'
ISTIO_PLURAL = 'virtualservices'
DEFAULT_GATEWAY = 'kubeflow/kubeflow-gateway'
DEFAULT_TIMEOUT = '3000s'
SINGLE_POD_STRATEGY = {
    'type': 'RollingUpdate',
    'rollingUpdate': {'maxSurge': 0, 'maxUnavailable': 1},
}

_HOST_LABEL_RE = re.compile(r'^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$')
_HEADER_NAME_RE = re.compile(r'^[A-Za-z0-9!#$%&\'*+.^_`|~-]+$')
_SERVICE_NAME_RE = re.compile(r'^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$')
_HPA_RESOURCE_RE = re.compile(r'^(cpu|mem|gpu|qps|custom:[A-Za-z0-9_\-]+)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*(%?)$')


def _api_exception():
    from kubernetes.client.rest import ApiException
    return ApiException


def _format_number(value):
    if float(value).is_integer():
        return str(int(value))
    return ('%.4f' % float(value)).rstrip('0').rstrip('.')


# ---------------- 流量分流 / 流量复制 / header 分流 ----------------

def parse_traffic_spec(spec):
    """解析 `service1:20%,service2:30%` → [{'service': str, 'weight': int}]。

    权重必须为百分比（0~100），总和不超过 100%；剩余流量归属当前服务。
    """
    if not spec or not str(spec).strip():
        return []
    result = []
    total = 0
    seen = set()
    for raw in re.split(r'[,;]', str(spec)):
        raw = raw.strip()
        if not raw:
            continue
        if ':' not in raw:
            raise ValueError(__('流量配置项格式非法（应为 服务名:百分比）：%r') % raw)
        service_name, traffic = raw.rsplit(':', 1)
        service_name = service_name.strip()
        traffic = traffic.strip()
        if not service_name or not _SERVICE_NAME_RE.match(service_name):
            raise ValueError(__('流量配置服务名非法：%r') % service_name)
        if not traffic.endswith('%'):
            raise ValueError(__('流量权重必须为百分比（示例 20%%）：%r') % raw)
        number = traffic[:-1].strip()
        if not number.isdigit():
            raise ValueError(__('流量权重必须为非负整数百分比：%r') % raw)
        weight = int(number)
        if weight > 100:
            raise ValueError(__('单条流量权重不能超过 100%%：%r') % raw)
        if service_name in seen:
            raise ValueError(__('流量配置中服务 %s 重复') % service_name)
        seen.add(service_name)
        total += weight
        result.append({'service': service_name, 'weight': weight})
    if total > 100:
        raise ValueError(__('流量权重总和不能超过 100%%（当前 %s%%）') % total)
    return result


def weighted_route_list(service_name, namespace, port, canary=None):
    """生成 Istio route 列表（canary 权重 + 当前服务剩余权重）。"""
    targets = parse_traffic_spec(canary)
    port = int(port)
    routes = []
    for item in targets:
        routes.append({
            'destination': {
                'host': '%s.%s.svc.cluster.local' % (item['service'], namespace),
                'port': {'number': port},
            },
            'weight': item['weight'],
        })
    total = sum(item['weight'] for item in targets)
    if total < 100:
        if not targets:
            routes.append({
                'destination': {
                    'host': '%s.%s.svc.cluster.local' % (service_name, namespace),
                    'port': {'number': port},
                },
            })
        else:
            routes.append({
                'destination': {
                    'host': '%s.%s.svc.cluster.local' % (service_name, namespace),
                    'port': {'number': port},
                },
                'weight': 100 - total,
            })
    return routes


def mirror_config(shadow, namespace, port):
    """流量复制：沿用既有语义只取第一条配置（`service:百分比`）。"""
    targets = parse_traffic_spec(shadow)
    if not targets:
        return None, None
    first = targets[0]
    mirror = {
        'host': '%s.%s.svc.cluster.local' % (first['service'], namespace),
        'port': {'number': int(port)},
    }
    return mirror, first['weight']


def parse_header_routes(service_or_value):
    """解析 header 分流配置：expand.header_routes，形如
    `[{"header":"x-canary","value":"v2","service":"svc-v2"}]`。"""
    if service_or_value is None:
        return []
    if hasattr(service_or_value, 'expand'):
        raw_expand = getattr(service_or_value, 'expand', '') or '{}'
        try:
            expand = json.loads(raw_expand) if not isinstance(raw_expand, dict) else raw_expand
        except (TypeError, ValueError) as e:
            raise ValueError(__('服务 expand 不是合法 JSON：%s') % e)
        raw = expand.get('header_routes') or []
    else:
        raw = service_or_value
    if isinstance(raw, str):
        if not raw.strip():
            return []
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise ValueError(__('header_routes 不是合法 JSON：%s') % e)
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError(__('header_routes 必须是数组'))
    routes = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(__('header_routes 第 %s 项必须是对象') % (index + 1))
        header = str(item.get('header', '')).strip()
        value = item.get('value')
        service_name = str(item.get('service', '')).strip()
        if not header or not _HEADER_NAME_RE.match(header):
            raise ValueError(__('header_routes 第 %s 项 header 非法：%r') % (index + 1, header))
        if value is None or not str(value).strip():
            raise ValueError(__('header_routes 第 %s 项缺少匹配值 value') % (index + 1))
        if not service_name or not _SERVICE_NAME_RE.match(service_name):
            raise ValueError(__('header_routes 第 %s 项目标 service 非法：%r') % (index + 1, service_name))
        routes.append({'header': header, 'value': str(value).strip(), 'service': service_name})
    return routes


def build_virtual_service(service_name, namespace, host, port, canary=None, shadow=None,
                          header_routes=None, gateways=None, timeout=DEFAULT_TIMEOUT):
    """生成 Istio VirtualService：header 精确匹配规则优先，其次按权重分流，附带 mirror 复制。"""
    if not host:
        raise ValueError(__('VirtualService host 不能为空'))
    port = int(port)
    http = []
    for item in header_routes or []:
        http.append({
            'match': [{'headers': {item['header']: {'exact': item['value']}}}],
            'route': [{
                'destination': {
                    'host': '%s.%s.svc.cluster.local' % (item['service'], namespace),
                    'port': {'number': port},
                },
            }],
            'timeout': timeout,
        })
    default_rule = {
        'route': weighted_route_list(service_name, namespace, port, canary),
        'timeout': timeout,
    }
    mirror, mirror_percent = mirror_config(shadow, namespace, port)
    if mirror:
        default_rule['mirror'] = mirror
        default_rule['mirrorPercentage'] = {'value': mirror_percent}
    http.append(default_rule)
    return {
        'apiVersion': '%s/%s' % (ISTIO_GROUP, ISTIO_VERSION),
        'kind': 'VirtualService',
        'metadata': {'name': service_name, 'namespace': namespace},
        'spec': {
            'gateways': list(gateways or [conf.get('INFERENCE_GATEWAY', DEFAULT_GATEWAY)]),
            'hosts': [host],
            'http': http,
        },
    }


def apply_virtual_service(k8s_client, body):
    """创建/替换 VirtualService（幂等 create-or-replace）。"""
    api = k8s_client.CustomObjectsApi
    ApiException = _api_exception()
    namespace = body['metadata']['namespace']
    name = body['metadata']['name']
    try:
        api.get_namespaced_custom_object(group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace,
                                         plural=ISTIO_PLURAL, name=name)
        api.replace_namespaced_custom_object(group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace,
                                             plural=ISTIO_PLURAL, name=name, body=body)
    except ApiException as e:
        if e.status != 404:
            raise
        api.create_namespaced_custom_object(group=ISTIO_GROUP, version=ISTIO_VERSION, namespace=namespace,
                                            plural=ISTIO_PLURAL, body=body)
    return {'kind': 'VirtualService', 'name': name, 'namespace': namespace}


# ---------------- 服务优先级（k8s PriorityClass） ----------------

def priority_is_high(priority):
    try:
        return int(priority) >= 1
    except (TypeError, ValueError):
        raise ValueError(__('服务优先级必须为整数（1=高，0=低），当前：%r') % (priority,))


def priority_class(priority):
    high = priority_is_high(priority)
    name = 'inference-high' if high else 'inference-low'
    return {
        'apiVersion': 'scheduling.k8s.io/v1',
        'kind': 'PriorityClass',
        'metadata': {'name': name},
        'value': 100000 if high else 1000,
        'globalDefault': False,
        'description': 'CubeStudio inference service high priority' if high
                       else 'CubeStudio inference service low priority',
    }


def priority_class_name(priority):
    return priority_class(priority)['metadata']['name']


def deployment_priority_patch(priority):
    return {'spec': {'template': {'spec': {'priorityClassName': priority_class_name(priority)}}}}


def sort_services_by_priority(services):
    """高优先级在前（用于资源紧张时的调度/排序场景）。"""
    return sorted(services, key=lambda s: -int(getattr(s, 'priority', 1) or 0))


def apply_priority_class(k8s_client, body):
    """创建 PriorityClass（集群级）；已存在则跳过（PriorityClass 字段不可变）。"""
    from kubernetes import client as k8s_models
    ApiException = _api_exception()
    api = k8s_models.SchedulingV1Api(k8s_client.v1.api_client)
    name = body['metadata']['name']
    try:
        api.read_priority_class(name=name)
        return {'kind': 'PriorityClass', 'name': name, 'created': False}
    except ApiException as e:
        if e.status != 404:
            raise
    api.create_priority_class(body=body)
    return {'kind': 'PriorityClass', 'name': name, 'created': True}


# ---------------- GPU / 自定义指标 HPA（autoscaling/v2） ----------------

def _custom_metric_name(kind, custom_metrics=None):
    defaults = {
        'gpu': conf.get('INFERENCE_GPU_HPA_METRIC', 'container_gpu_usage'),
        'qps': conf.get('INFERENCE_QPS_HPA_METRIC', 'istio_requests_per_second'),
    }
    if custom_metrics:
        defaults.update(custom_metrics)
    return defaults[kind]


def parse_hpa_metrics(hpa, gpu_num=None, custom_metrics=None):
    """解析 hpa 配置（cpu:50%,mem:50%,gpu:50%,qps:100,custom:<metric>:10）→ autoscaling/v2 metrics。

    gpu 指标仅当 gpu_num>=1 时保留（沿用既有 deploy 行为：无 GPU 申请不建 GPU 指标）。
    """
    if not hpa:
        return []
    tokens = [t.strip() for t in re.split(r'[,;]', str(hpa)) if t.strip()]
    metrics = []
    for token in tokens:
        match = _HPA_RESOURCE_RE.match(token)
        if not match:
            raise ValueError(__('弹性伸缩指标格式非法：%r（示例 cpu:50%%,mem:50%%,gpu:50%%,qps:100）') % token)
        kind, value_text, percent = match.group(1), match.group(2), match.group(3)
        value = float(value_text)
        if kind in ('cpu', 'mem'):
            if not percent:
                raise ValueError(__('资源利用率指标必须带百分号：%r') % token)
            if value <= 0 or value > 100:
                raise ValueError(__('资源利用率必须在 (0,100] 范围内：%r') % token)
            resource_name = 'cpu' if kind == 'cpu' else 'memory'
            metrics.append({
                'type': 'Resource',
                'resource': {
                    'name': resource_name,
                    'target': {'type': 'Utilization', 'averageUtilization': int(value)},
                },
            })
        elif kind == 'gpu':
            if gpu_num is not None and gpu_num < 1:
                continue
            if value <= 0 or value > 100:
                raise ValueError(__('GPU 利用率必须在 (0,100] 范围内：%r') % token)
            metrics.append({
                'type': 'Pods',
                'pods': {
                    'metric': {'name': _custom_metric_name('gpu', custom_metrics)},
                    'target': {'type': 'AverageValue', 'averageValue': _format_number(value / 100.0)},
                },
            })
        elif kind == 'qps':
            metrics.append({
                'type': 'Pods',
                'pods': {
                    'metric': {'name': _custom_metric_name('qps', custom_metrics)},
                    'target': {'type': 'AverageValue', 'averageValue': _format_number(value)},
                },
            })
        else:  # custom:<metric>
            metric_name = kind.split(':', 1)[1]
            metrics.append({
                'type': 'Pods',
                'pods': {
                    'metric': {'name': metric_name},
                    'target': {'type': 'AverageValue', 'averageValue': _format_number(value)},
                },
            })
    return metrics


def build_hpa(name, namespace, min_replicas, max_replicas, hpa, gpu_num=None, custom_metrics=None):
    """生成 autoscaling/v2 HorizontalPodAutoscaler。"""
    min_replicas = int(min_replicas)
    max_replicas = int(max_replicas)
    if min_replicas < 0:
        raise ValueError(__('hpa minReplicas 不能为负'))
    if max_replicas < min_replicas:
        raise ValueError(__('hpa maxReplicas(%s) 不能小于 minReplicas(%s)') % (max_replicas, min_replicas))
    metrics = parse_hpa_metrics(hpa, gpu_num=gpu_num, custom_metrics=custom_metrics)
    if not metrics:
        raise ValueError(__('弹性伸缩配置未解析出有效指标：%r') % (hpa,))
    return {
        'apiVersion': 'autoscaling/v2',
        'kind': 'HorizontalPodAutoscaler',
        'metadata': {'name': name, 'namespace': namespace},
        'spec': {
            'scaleTargetRef': {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': name},
            'minReplicas': min_replicas,
            'maxReplicas': max_replicas,
            'metrics': metrics,
        },
    }


def apply_hpa(k8s_client, body):
    """幂等应用 HPA（autoscaling/v2）：存在即替换，否则创建。"""
    namespace = body['metadata']['namespace']
    name = body['metadata']['name']
    ApiException = _api_exception()
    api = k8s_client.autoscalev2
    try:
        api.read_namespaced_horizontal_pod_autoscaler(name=name, namespace=namespace)
        api.replace_namespaced_horizontal_pod_autoscaler(name=name, namespace=namespace, body=body)
    except ApiException as e:
        if e.status != 404:
            raise
        api.create_namespaced_horizontal_pod_autoscaler(namespace=namespace, body=body)
    return {'kind': 'HorizontalPodAutoscaler', 'name': name, 'namespace': namespace}


def build_hpa_for_service(service):
    """按 InferenceService 字段构造 HPA；cronhpa 互斥沿用既有裁决。"""
    if getattr(service, 'cronhpa', ''):
        raise ValueError(__('弹性伸缩 hpa 与定时伸缩 cronhpa 互斥，请只配置其一'))
    if not getattr(service, 'hpa', ''):
        return None
    if int(service.max_replicas) <= int(service.min_replicas):
        return None
    from myapp.utils import core
    gpu_num, _, _ = core.get_gpu(str(service.resource_gpu or '0'))
    namespace = getattr(service, 'namespace', '') or service.project.service_namespace
    return build_hpa(service.name, namespace, service.min_replicas, service.max_replicas,
                     service.hpa, gpu_num=gpu_num)


# ---------------- 单 Pod 滚动发布 / 禁用 Service LB ----------------

def _service_expand(service):
    raw = getattr(service, 'expand', '') or '{}'
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as e:
        raise ValueError(__('服务 expand 不是合法 JSON：%s') % e)
    if not isinstance(value, dict):
        raise ValueError(__('服务 expand 必须是 JSON 对象'))
    return value


def deployment_strategy(service):
    """单 Pod 滚动发布：expand.single_pod_rollout 为真时返回 maxSurge=0/maxUnavailable=1；否则 None。"""
    expand = _service_expand(service)
    flag = expand.get('single_pod_rollout')
    if isinstance(flag, str):
        flag = flag.strip().lower() in ('1', 'true', 'yes', 'on')
    if not flag:
        return None
    return {
        'type': SINGLE_POD_STRATEGY['type'],
        'rollingUpdate': dict(SINGLE_POD_STRATEGY['rollingUpdate']),
    }


def apply_deployment_strategy(k8s_client, namespace, name, strategy=None):
    body = {'spec': {'strategy': strategy or SINGLE_POD_STRATEGY}}
    k8s_client.AppsV1Api.patch_namespaced_deployment(name=name, namespace=namespace, body=body)
    return {'kind': 'Deployment', 'name': name, 'namespace': namespace, 'strategy': body['spec']['strategy']}


def load_balancer_disabled(service=None, env=None, expand=None):
    """禁用 Service 负载均衡：env 含 disable_load_balancer=true 或 expand.disable_load_balancer。"""
    if service is not None:
        if env is None:
            env = getattr(service, 'env', '') or ''
        if expand is None:
            try:
                expand = _service_expand(service)
            except ValueError:
                expand = {}
    if env and 'disable_load_balancer=true' in str(env).lower().replace(' ', ''):
        return True
    flag = (expand or {}).get('disable_load_balancer')
    if isinstance(flag, str):
        return flag.strip().lower() in ('1', 'true', 'yes', 'on')
    return bool(flag)


def build_service_manifest(name, namespace, selector, ports, service_type='ClusterIP',
                           disable_load_balancer=False, annotations=None, external_ip=None,
                           username=None):
    """生成 k8s Service（禁用 LB 时为 headless clusterIP=None）。"""
    if disable_load_balancer and service_type != 'ClusterIP':
        raise ValueError(__('禁用负载均衡（headless）仅支持 ClusterIP 类型，当前 type=%s') % service_type)
    service_ports = []
    port_list = [int(p) for p in ports.split(',')] if isinstance(ports, str) else [int(p) for p in ports]
    for index, port in enumerate(port_list):
        service_ports.append({
            'name': 'http%s' % index,
            'port': port,
            'targetPort': port,
            'protocol': 'TCP',
        })
    spec = {
        'type': service_type,
        'selector': dict(selector or {}),
        'ports': service_ports,
    }
    if disable_load_balancer:
        spec['clusterIP'] = 'None'
    if external_ip:
        spec['externalIPs'] = list(external_ip)
    metadata = {'name': name, 'namespace': namespace, 'labels': dict(selector or {})}
    if annotations:
        metadata['annotations'] = dict(annotations)
    return {'apiVersion': 'v1', 'kind': 'Service', 'metadata': metadata, 'spec': spec}


# ---------------- 泛域名 / host 校验 ----------------

def _is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def normalize_host(host):
    """剥离 scheme/path/port，小写化（不接受含用户信息等奇怪 URI）。"""
    if host is None:
        return ''
    text = str(host).strip()
    if not text:
        return ''
    text = text.replace('http://', '').replace('https://', '')
    if '/' in text:
        text = text[:text.index('/')]
    if text.startswith('['):  # IPv6 literal
        end = text.find(']')
        if end == -1:
            raise ValueError(__('host 非法（IPv6 缺少右括号）：%r') % host)
        text = text[1:end]
    elif text.count(':') == 1:
        text = text.split(':', 1)[0]
    text = text.rstrip('.').lower()
    return text


def validate_host(host, service_domain=None, strict_suffix=False):
    """校验推理服务 host/泛域名规则：IP 直接通过；域名按 RFC1123 label 校验，可选要求落在泛域名后缀内。"""
    normalized = normalize_host(host)
    if not normalized:
        return ''
    if _is_ip(normalized):
        if strict_suffix:
            raise ValueError(__('IP 地址 %s 不属于泛域名 %s') % (normalized, service_domain or ''))
        return normalized
    if len(normalized) > 253:
        raise ValueError(__('host 长度不能超过 253：%r') % host)
    labels = normalized.split('.')
    for label in labels:
        if not _HOST_LABEL_RE.match(label):
            raise ValueError(__('host 标签非法（仅小写字母/数字/中划线）：%r' % label))
    if strict_suffix:
        domain = normalize_host(service_domain)
        if not domain:
            raise ValueError(__('未配置 SERVICE_DOMAIN，无法校验泛域名 host=%r') % host)
        if domain.startswith('*.'):
            domain = domain[2:]
        if not (normalized == domain or normalized.endswith('.' + domain)):
            raise ValueError(__('host %s 不匹配泛域名 *.%s') % (normalized, domain))
    return normalized


def host_matches_wildcard(host, service_domain):
    domain = normalize_host(service_domain)
    if domain.startswith('*.'):
        domain = domain[2:]
    normalized = normalize_host(host)
    if not normalized or not domain or _is_ip(normalized):
        return False
    return normalized == domain or normalized.endswith('.' + domain)


# ---------------- 配置文件挂载（ConfigMap） ----------------

def parse_config_blocks(text):
    """解析 `---文件名\\n内容` 多块配置（与 deploy 的 inference_config 格式一致）→ {文件名: 内容}。"""
    if not text or not str(text).strip():
        return {}
    blocks = str(text).strip().split('\n---')
    data = {}
    for raw in blocks:
        raw = raw.strip()
        if not raw:
            continue
        lines = raw.split('\n')
        filename = re.sub(r'^-*', '', lines[0]).strip()
        content = '\n'.join(lines[1:])
        if not filename:
            raise ValueError(__('配置文件缺少文件名（首行应为 ---文件名）'))
        if '/' in filename or '\\' in filename or filename in ('.', '..'):
            raise ValueError(__('配置文件名不能包含路径：%r') % filename)
        if not content.strip():
            continue
        data[filename] = content
    return data


def build_configmap(name, namespace, data, labels=None):
    if not isinstance(data, dict) or not data:
        raise ValueError(__('ConfigMap data 不能为空'))
    return {
        'apiVersion': 'v1',
        'kind': 'ConfigMap',
        'metadata': {'name': name, 'namespace': namespace, 'labels': dict(labels or {})},
        'data': dict(data),
    }


def config_volume_mount_mount(volume_mount, configmap_name, mount_path='/config/'):
    """把生成好的 ConfigMap 追加到容器的 volume_mount 字符串（对齐 deploy 既有拼接方式）。"""
    existing = (volume_mount or '').strip().strip(',')
    item = '%s(configmap):%s' % (configmap_name, mount_path)
    return '%s,%s' % (existing, item) if existing else item


# ---------------- 汇总：服务 traffic 预览计划 ----------------

def build_traffic_plan(service, host=None, service_domain=None):
    """汇总某推理服务按当前字段可生成的全部 traffic/增强配置（不触集群）。"""
    namespace = getattr(service, 'namespace', '') or service.project.service_namespace
    ports = str(getattr(service, 'ports', '80') or '80').replace('，', ',').split(',')
    port = int(ports[0].strip())
    domain = service_domain
    if not domain:
        project = getattr(service, 'project', None)
        cluster = getattr(project, 'cluster', {}) if project else {}
        domain = cluster.get('SERVICE_DOMAIN') or conf.get('SERVICE_DOMAIN', '')
    raw_host = host
    if raw_host is None:
        if getattr(service, 'host', ''):
            raw_host = service.host
        else:
            raw_host = '%s.%s' % (service.name, domain) if domain else ''
    normalized_host = validate_host(raw_host, domain, strict_suffix=False) if raw_host else ''
    header_routes = parse_header_routes(service)
    virtual_service = None
    if normalized_host and not _is_ip(normalized_host):
        virtual_service = build_virtual_service(
            service.name, namespace, normalized_host, port,
            canary=getattr(service, 'canary', ''),
            shadow=getattr(service, 'shadow', ''),
            header_routes=header_routes,
        )
    hpa = build_hpa_for_service(service)
    expand = _service_expand(service)
    config_data = parse_config_blocks(getattr(service, 'inference_config', ''))
    configmap = build_configmap(service.name, namespace, config_data, labels={'app': service.name}) if config_data else None
    strategy = deployment_strategy(service)
    disable_lb = load_balancer_disabled(service, expand=expand)
    return {
        'service': {
            'id': getattr(service, 'id', None),
            'name': service.name,
            'namespace': namespace,
            'port': port,
            'host': normalized_host,
            'host_matches_wildcard': host_matches_wildcard(normalized_host, domain) if normalized_host else False,
        },
        'virtual_service': virtual_service,
        'header_routes': header_routes,
        'hpa': hpa,
        'priority_class': priority_class(getattr(service, 'priority', 1)),
        'deployment_strategy': strategy,
        'disable_load_balancer': disable_lb,
        'configmap': configmap,
        'config_volume_mount': config_volume_mount_mount(getattr(service, 'volume_mount', ''), service.name) if config_data else '',
    }
