"""平台监控接口（WP-D / L65-1~5、L65-8）：/monitor/api/machine、/monitor/api/pod、/monitor/api/inference。

数据源为 Prometheus（指标由 OSS exporter 采集：node-exporter / kubelet cAdvisor / DCGM exporter /
华为 npu-exporter / HAMi vGPU monitor 经 recording rules 映射 / Istio），平台只做 PromQL 查询与聚合展示，
不自研采集。PromQL 与现有 Grafana 看板（install/kubernetes/prometheus/grafana/dashboard/*.json）同源。
Prometheus 不可达/查询失败由 py_metrics 显式抛错（不静默返回空表）。
"""
import re

from flask import request
from flask_appbuilder.baseviews import expose_api

from myapp import app, appbuilder
from myapp.utils.py.py_metrics import PrometheusClient
from .baseFormApi import MyappFormRestApi

conf = app.config


def _escape_label(value):
    return str(value).replace('\\', '\\\\').replace('"', '\\"')


def _selector(clauses):
    """[(label, op, value)] -> Prometheus label selector 串；无匹配条件返回空串（不带空花括号）。"""
    if not clauses:
        return ''
    parts = ['%s%s"%s"' % (label, op, _escape_label(value)) for label, op, value in clauses]
    return '{' + ','.join(parts) + '}'


def _like(value):
    return '.*%s.*' % re.sub(r'([\\.^$*+?()\[\]{}|])', r'\\\1', str(value))


def machine_queries(instance=''):
    """机器指标 PromQL（与 Grafana node/all-node/dcgm 看板同源）。"""
    inst = [('instance', '=~', _like(instance))] if instance else []
    sel = _selector(inst)
    return {
        'cpu_usage': '100 - (avg by (instance) (rate(node_cpu_seconds_total%s[5m])) * 100)'
                     % _selector(inst + [('mode', '=', 'idle')]),
        'memory_usage': '(1 - sum by (instance) (node_memory_MemAvailable_bytes%s) / sum by (instance) (node_memory_MemTotal_bytes%s)) * 100' % (sel, sel),
        'net_rx_bytes': 'sum by (instance) (rate(node_network_receive_bytes_total%s[5m]))'
                        % _selector(inst + [('device', '!~', 'lo')]),
        'net_tx_bytes': 'sum by (instance) (rate(node_network_transmit_bytes_total%s[5m]))'
                        % _selector(inst + [('device', '!~', 'lo')]),
        'disk_read_bytes': 'sum by (instance) (rate(node_disk_read_bytes_total%s[5m]))' % sel,
        'disk_write_bytes': 'sum by (instance) (rate(node_disk_written_bytes_total%s[5m]))' % sel,
        'ib_rx_bytes': 'sum by (instance) (rate(node_infiniband_port_data_received_bytes_total%s[5m]))' % sel,
        'ib_tx_bytes': 'sum by (instance) (rate(node_infiniband_port_data_transmitted_bytes_total%s[5m]))' % sel,
        'gpu_util': 'avg by (instance) (DCGM_FI_DEV_GPU_UTIL%s)' % sel,
        'gpu_memory_usage': 'avg by (instance) (DCGM_FI_DEV_FB_USED%s / (DCGM_FI_DEV_FB_USED%s + DCGM_FI_DEV_FB_FREE%s)) * 100' % (sel, sel, sel),
        'npu_util': 'avg by (instance) (npu_chip_info_utilization%s)' % sel,
        'npu_memory_used_bytes': 'sum by (instance) (npu_chip_info_used_memory%s)' % sel,
    }


def pod_queries(namespace='', pod=''):
    clauses = [('container', '!=', 'POD'), ('container', '!=', '')]
    if namespace:
        clauses.append(('namespace', '=', namespace))
    if pod:
        clauses.append(('pod', '=~', _like(pod)))
    sel = _selector(clauses)
    ns_clauses = [('namespace', '=', namespace)] if namespace else []
    pod_clauses = [('pod', '=~', _like(pod))] if pod else []
    return {
        'cpu_cores': 'sum by (namespace, pod) (rate(container_cpu_usage_seconds_total%s[5m]))' % sel,
        'memory_bytes': 'sum by (namespace, pod) (container_memory_working_set_bytes%s)' % sel,
        'gpu_util': 'avg by (namespace, pod) (DCGM_FI_DEV_GPU_UTIL%s)' % _selector(ns_clauses + pod_clauses),
        'npu_util': 'avg by (namespace, pod_name) (npu_chip_info_utilization%s)' % _selector(
            ([('namespace', '=', namespace)] if namespace else []) +
            ([('pod_name', '=~', _like(pod))] if pod else [])),
        'net_rx_bytes': 'sum by (namespace, pod) (rate(container_network_receive_bytes_total%s[5m]))'
                        % _selector(ns_clauses + pod_clauses),
        'net_tx_bytes': 'sum by (namespace, pod) (rate(container_network_transmit_bytes_total%s[5m]))'
                        % _selector(ns_clauses + pod_clauses),
    }


def inference_queries(namespace='service', service=''):
    clauses = [('destination_service_namespace', '=', namespace)]
    if service:
        clauses.append(('destination_workload', '=~', _like(service)))
    sel = _selector(clauses)
    return {
        'qps': 'sum by (destination_workload) (rate(istio_requests_total%s[1m]))' % sel,
        'request_bytes_per_sec': 'sum by (destination_workload) (rate(istio_request_bytes_sum%s[1m]))' % sel,
        'response_bytes_per_sec': 'sum by (destination_workload) (rate(istio_response_bytes_sum%s[1m]))' % sel,
    }


def inference_resource_queries(service, namespace='service'):
    """单个推理服务（按 pod 名/工作负载名前缀匹配）的 GPU/NPU/vGPU 资源查询。"""
    pod_sel = _selector([('pod', '=~', _like(service))] + ([('namespace', '=', namespace)] if namespace else []))
    npu_sel = _selector([('pod_name', '=~', _like(service))])
    vgpu_sel = _selector([('podname', '=~', _like(service))] +
                         ([('podnamespace', '=', namespace)] if namespace else []))
    return {
        'gpu_util': 'avg (DCGM_FI_DEV_GPU_UTIL%s)' % pod_sel,
        'npu_util': 'avg (npu_chip_info_utilization%s)' % npu_sel,
        'npu_memory_used_bytes': 'sum (npu_chip_info_used_memory%s)' % npu_sel,
        'vgpu_allocated_bytes': 'sum (vGPUPodsDeviceAllocated%s)' % vgpu_sel,
        'vgpu_memory_percent': 'avg (vGPUMemoryPercentage%s) * 100' % vgpu_sel,
    }


def _round(value):
    return round(float(value), 2)


def _merge_rows(rows, vector, key_fn, field, convert=None):
    for item in vector or []:
        key = key_fn(item.get('metric') or {})
        if not key:
            continue
        row = rows.setdefault(key, {})
        value = item['value']
        row[field] = _round(convert(value) if convert else value)


def _machine_rows(client, instance):
    queries = machine_queries(instance)
    rows = {}
    _merge_rows(rows, client.query(queries['cpu_usage']), lambda m: m.get('instance'), 'cpu_usage')
    _merge_rows(rows, client.query(queries['memory_usage']), lambda m: m.get('instance'), 'memory_usage')
    for field in ('net_rx_bytes', 'net_tx_bytes', 'disk_read_bytes', 'disk_write_bytes', 'ib_rx_bytes',
                  'ib_tx_bytes', 'gpu_util', 'gpu_memory_usage', 'npu_util', 'npu_memory_used_bytes'):
        _merge_rows(rows, client.query(queries[field]), lambda m: m.get('instance'), field)
    nodes = [dict({'instance': instance_name}, **rows[instance_name]) for instance_name in sorted(rows)]
    return {'nodes': nodes, 'queries': queries}


def _pod_rows(client, namespace, pod):
    queries = pod_queries(namespace, pod)
    rows = {}
    for field in ('cpu_cores', 'memory_bytes', 'gpu_util', 'net_rx_bytes', 'net_tx_bytes'):
        _merge_rows(rows, client.query(queries[field]),
                    lambda m: '%s/%s' % (m.get('namespace', ''), m.get('pod', ''))
                    if m.get('pod') else None, field)
    _merge_rows(rows, client.query(queries['npu_util']),
                lambda m: '%s/%s' % (m.get('namespace', ''), m.get('pod_name', ''))
                if m.get('pod_name') else None, 'npu_util')
    pods = []
    for key in sorted(rows):
        namespace_name, pod_name = key.split('/', 1)
        pods.append(dict({'namespace': namespace_name, 'pod': pod_name}, **rows[key]))
    return {'pods': pods, 'queries': queries}


def _inference_rows(client, namespace, service):
    queries = inference_queries(namespace, service)
    rows = {}
    for field in ('qps', 'request_bytes_per_sec', 'response_bytes_per_sec'):
        _merge_rows(rows, client.query(queries[field]),
                    lambda m: m.get('destination_workload') or None, field)
    services = []
    for name in sorted(rows):
        row = dict({'service': name}, **rows[name])
        resource_queries = inference_resource_queries(name, namespace)
        for field, expr in resource_queries.items():
            vector = client.query(expr)
            if vector:
                row[field] = _round(vector[0]['value'])
        services.append(row)
    return {'services': services, 'queries': queries}


class Monitor(MyappFormRestApi):
    route_base = '/monitor/api'

    @expose_api(description="机器监控：GPU/CPU/内存/网络 IO/磁盘 IO/IB/NPU", url="/machine", methods=["GET"])
    def machine(self):
        instance = (request.args.get('instance') or '').strip()
        client = PrometheusClient()
        return {'status': 0, 'message': 'success', 'result': _machine_rows(client, instance)}

    @expose_api(description="Pod 监控：CPU/内存/GPU/NPU/网络 IO", url="/pod", methods=["GET"])
    def pod(self):
        namespace = (request.args.get('namespace') or '').strip()
        pod = (request.args.get('pod') or '').strip()
        client = PrometheusClient()
        return {'status': 0, 'message': 'success', 'result': _pod_rows(client, namespace, pod)}

    @expose_api(description="推理服务监控：QPS/吞吐/GPU/NPU/vGPU", url="/inference", methods=["GET"])
    def inference(self):
        namespace = (request.args.get('namespace') or 'service').strip()
        service = (request.args.get('service') or '').strip()
        client = PrometheusClient()
        return {'status': 0, 'message': 'success', 'result': _inference_rows(client, namespace, service)}


appbuilder.add_api(Monitor)
