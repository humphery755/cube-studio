"""OpenCost（CNCF，Apache-2.0）客户端：只读查询 /allocation 并归一化为平台行。

计量与成本分摊由 OpenCost 承担（自定义单价走其 custom pricing ConfigMap，见
install/kubernetes/opencost/）；本模块只做 HTTP 适配，不本地计价。
配置：OPENCOST_API_URL（未配置显式报错）、OPENCOST_API_TOKEN（可选 Bearer）。
OpenCost 返回 ramByteHours 为字节·小时，平台统一折算 GiB·小时。
"""
import json

import requests

from myapp.exceptions import MyappException
from myapp.utils.billing import conf_value

TIMEOUT = 15
GIB = 1024 ** 3
DEFAULT_AGGREGATE = 'cluster,namespace,pod'


def require_opencost():
    """OPENCOST_API_URL 未配置时显式失败（不静默返回空用量）。"""
    url = conf_value('OPENCOST_API_URL')
    if not url:
        raise MyappException('未配置 OPENCOST_API_URL，请先部署 OpenCost（见 install/kubernetes/opencost/README.md）')
    return url.rstrip('/')


def _headers():
    headers = {'Accept': 'application/json'}
    token = conf_value('OPENCOST_API_TOKEN')
    if token:
        headers['Authorization'] = 'Bearer %s' % token
    return headers


def raw_allocation(window, aggregate=DEFAULT_AGGREGATE, step=None, resolution=None,
                   include_idle=False, share_idle=False):
    """GET /allocation，返回首个时间步的 allocation 映射 {name: allocation}。

    window 为 OpenCost 语法（today / yesterday / 30m / 7d / "start,end" RFC3339 或 unix 秒）。
    """
    url = require_opencost() + '/allocation'
    params = {
        'window': window,
        'aggregate': aggregate,
        'includeIdle': 'true' if include_idle else 'false',
        'shareIdle': 'true' if share_idle else 'false',
    }
    if step:
        params['step'] = step
    if resolution:
        params['resolution'] = resolution
    try:
        resp = requests.get(url, params=params, headers=_headers(), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise MyappException('OpenCost 不可达：%s' % e)
    if resp.status_code != 200:
        raise MyappException('OpenCost 查询失败（HTTP %s）：%s' % (resp.status_code, resp.text[:300]))
    payload = resp.json()
    if payload.get('code') != 200:
        raise MyappException('OpenCost 返回错误：code=%s status=%s' % (payload.get('code'), payload.get('status')))
    data = payload.get('data')
    if not isinstance(data, list):
        raise MyappException('OpenCost 返回缺少 data 数组')
    return data[0] if data else {}


def normalize_allocation(name, allocation):
    """OpenCost allocation 对象 → 平台统一行（成本单位元，内存折算 GiB·小时）。"""
    properties = allocation.get('properties') or {}
    window = allocation.get('window') or {}
    labels = allocation.get('labels') or {}
    if isinstance(labels, str):
        labels = json.loads(labels)
    return {
        'name': allocation.get('name') or name,
        'cluster': properties.get('cluster', ''),
        'namespace': properties.get('namespace', ''),
        'pod': properties.get('pod', ''),
        'container': properties.get('container', ''),
        'controller': properties.get('controller', ''),
        'controller_kind': properties.get('controllerKind', ''),
        'node': properties.get('node', ''),
        'labels': labels,
        'window_start': window.get('start', ''),
        'window_end': window.get('end', ''),
        'minutes': float(allocation.get('minutes', 0) or 0),
        'cpu_core_hours': float(allocation.get('cpuCoreHours', 0) or 0),
        'ram_gb_hours': round(float(allocation.get('ramByteHours', 0) or 0) / GIB, 6),
        'gpu_hours': float(allocation.get('gpuHours', 0) or 0),
        'cpu_cost': float(allocation.get('cpuCost', 0) or 0),
        'ram_cost': float(allocation.get('ramCost', 0) or 0),
        'gpu_cost': float(allocation.get('gpuCost', 0) or 0),
        'pv_cost': float(allocation.get('pvCost', 0) or 0),
        'network_cost': float(allocation.get('networkCost', 0) or 0),
        'shared_cost': float(allocation.get('sharedCost', 0) or 0),
        'external_cost': float(allocation.get('externalCost', 0) or 0),
        'total_cost': float(allocation.get('totalCost', 0) or 0),
    }


def allocation_rows(window, aggregate=DEFAULT_AGGREGATE, **kwargs):
    """OpenCost /allocation → 归一化行列表。"""
    allocations = raw_allocation(window, aggregate=aggregate, **kwargs)
    return [normalize_allocation(name, allocation) for name, allocation in allocations.items()]
