"""算力市场：各集群节点空闲 GPU/CPU/内存与 RENTAL_PRICES 单价（节点数据来自 k8s，不可达显式上抛）。"""
from myapp import app
from myapp.exceptions import MyappException
from myapp.utils.rental import cluster_k8s

conf = app.config
GPU_RESOURCE = 'nvidia.com/gpu'
TAINT_BLOCK_EFFECTS = ('NoSchedule', 'NoExecute')

_MEMORY_UNITS = (
    ('Ki', 1 / 1024 ** 2),
    ('Mi', 1 / 1024),
    ('Gi', 1),
    ('Ti', 1024),
    ('K', 1 / 1024 ** 2),
    ('M', 1 / 1024),
    ('G', 1),
    ('T', 1024),
)


def _cpu(value):
    """k8s CPU 数量串（8 / 500m）→ 核数。"""
    text = str(value if value is not None else '0').strip()
    if text.endswith('m'):
        return round(float(text[:-1]) / 1000.0, 3)
    return round(float(text), 3)


def _memory_gb(value):
    """k8s 内存数量串（32Gi / 512Mi）→ GB。"""
    text = str(value if value is not None else '0').strip()
    for suffix, factor in _MEMORY_UNITS:
        if text.endswith(suffix):
            return round(float(text[:-len(suffix)]) * factor, 3)
    return round(float(text) / 1024 ** 3, 3)


def rental_prices():
    prices = conf.get('RENTAL_PRICES')
    if not prices:
        raise MyappException('RENTAL_PRICES 未配置')
    return prices


def price_for_gpu_type(gpu_type):
    """按 gpu-type 取每小时单价（大小写不敏感）；未配置该卡型返回 None 由调用方显式拒绝。"""
    prices = rental_prices()
    key = (gpu_type or '').strip().upper()
    for name, price in prices.items():
        if str(name).strip().upper() == key:
            return float(price)
    return None


def used_by_node(k8s_client):
    """按节点聚合 Pod 请求资源（Pending/Running 占用，Succeeded/Failed 不占）。"""
    used = {}
    pods = k8s_client.v1.list_pod_for_all_namespaces(watch=False).items or []
    for pod in pods:
        phase = pod.status.phase if pod.status else ''
        if phase in ('Succeeded', 'Failed'):
            continue
        node_name = pod.spec.node_name
        if not node_name:
            continue
        row = used.setdefault(node_name, {'cpu': 0.0, 'memory': 0.0, 'gpu': 0.0})
        for container in pod.spec.containers or []:
            requests = (container.resources.requests if container.resources else None) or {}
            row['cpu'] += _cpu(requests.get('cpu', '0'))
            row['memory'] += _memory_gb(requests.get('memory', '0'))
            row['gpu'] += float(requests.get(GPU_RESOURCE, 0) or 0)
    return used


def node_market_row(node, used_row):
    labels = node.metadata.labels or {}
    allocatable = node.status.allocatable or {}
    conditions = node.status.conditions or []
    ready = any(cond.type == 'Ready' and cond.status == 'True' for cond in conditions)
    taints = node.spec.taints or []
    schedulable = not any(taint.effect in TAINT_BLOCK_EFFECTS for taint in taints)

    cpu_total = _cpu(allocatable.get('cpu', '0'))
    memory_total = _memory_gb(allocatable.get('memory', '0'))
    gpu_total = int(float(allocatable.get(GPU_RESOURCE, 0) or 0))
    cpu_used = round(used_row.get('cpu', 0.0), 2)
    memory_used = round(used_row.get('memory', 0.0), 2)
    gpu_used = int(used_row.get('gpu', 0.0))

    rentable = ready and schedulable
    gpu_type = labels.get('gpu-type', '')
    unit_price = price_for_gpu_type(gpu_type) if gpu_type else None
    row = {
        'node': node.metadata.name,
        'status': 'Ready' if ready else 'NotReady',
        'schedulable': schedulable,
        'gpu_type': gpu_type,
        'labels': labels,
        'cpu_total': round(cpu_total, 2),
        'cpu_used': cpu_used,
        'cpu_free': round(max(0.0, cpu_total - cpu_used), 2) if rentable else 0,
        'memory_total': round(memory_total, 2),
        'memory_used': memory_used,
        'memory_free': round(max(0.0, memory_total - memory_used), 2) if rentable else 0,
        'gpu_total': gpu_total,
        'gpu_used': gpu_used,
        'gpu_free': max(0, gpu_total - gpu_used) if rentable else 0,
        'price_per_gpu_hour': unit_price,
        'whole_machine_price_per_hour': round(unit_price * gpu_total, 4) if unit_price is not None else None,
    }
    return row


def cluster_market(cluster_name, k8s_client=None):
    """单集群节点市场明细：k8s 不可达/集群未登记显式上抛，不返回空列表伪装成功。"""
    clusters = conf.get('CLUSTERS', {}) or {}
    if cluster_name not in clusters:
        raise MyappException('集群 %s 不存在' % cluster_name)
    k8s = k8s_client or cluster_k8s(cluster_name)
    nodes = k8s.v1.list_node().items or []
    used = used_by_node(k8s)
    return [node_market_row(node, used.get(node.metadata.name, {})) for node in nodes]


def market_overview():
    """全集群算力市场：价格表 + 每集群节点空闲资源。"""
    clusters = conf.get('CLUSTERS', {}) or {}
    if not clusters:
        raise MyappException('CLUSTERS 未配置')
    result = {'prices': rental_prices(), 'clusters': []}
    for name in clusters:
        result['clusters'].append({'name': name, 'nodes': cluster_market(name)})
    return result
