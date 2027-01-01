"""平台监控（WP-D / L65-1~5、L65-8）：Prometheus 客户端 + /monitor/api + npu/vgpu 清单静态检查。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_monitor.py'
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import requests

from myapp import app, conf
from myapp.utils.py.py_metrics import PrometheusClient, PrometheusError
from myapp.views import view_monitor
from myapp.views.view_monitor import (
    Monitor,
    _inference_rows,
    _machine_rows,
    _pod_rows,
    inference_queries,
    machine_queries,
    pod_queries,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DASHBOARD_DIR = os.path.join(REPO_ROOT, 'install', 'kubernetes', 'prometheus', 'grafana', 'dashboard')
VGPU_DIR = os.path.join(REPO_ROOT, 'install', 'kubernetes', 'prometheus', 'vgpu-exporter')


def _resp(payload, status_code=200):
    resp = mock.Mock(status_code=status_code, text='')
    resp.json.return_value = payload
    return resp


def _vector(*items):
    return {'status': 'success', 'data': {'resultType': 'vector', 'result': [
        {'metric': metric, 'value': [1700000000, str(value)]} for metric, value in items
    ]}}


class TestPrometheusClient(unittest.TestCase):

    def setUp(self):
        self.client = PrometheusClient(host='prometheus.monitoring:9090', timeout=5)

    def test_query_parses_vector(self):
        with mock.patch('myapp.utils.py.py_metrics.requests.get',
                        return_value=_resp(_vector(({'instance': '10.0.0.1:9100'}, 12.5)))) as get:
            rows = self.client.query('up')
        self.assertEqual(rows, [{'metric': {'instance': '10.0.0.1:9100'}, 'value': 12.5}])
        args, kwargs = get.call_args
        self.assertEqual(args[0], 'http://prometheus.monitoring:9090/api/v1/query')
        self.assertEqual(kwargs['params'], {'query': 'up'})
        self.assertEqual(kwargs['timeout'], 5)

    def test_query_http_error_raises(self):
        resp = _resp({}, status_code=503)
        resp.text = 'unavailable'
        with mock.patch('myapp.utils.py.py_metrics.requests.get', return_value=resp):
            with self.assertRaises(PrometheusError) as ctx:
                self.client.query('up')
        self.assertEqual(ctx.exception.status, 503)

    def test_query_status_error_raises(self):
        payload = {'status': 'error', 'error': 'parse error'}
        with mock.patch('myapp.utils.py.py_metrics.requests.get', return_value=_resp(payload)):
            with self.assertRaises(PrometheusError) as ctx:
                self.client.query('up')
        self.assertIn('parse error', str(ctx.exception))

    def test_query_invalid_json_raises(self):
        resp = mock.Mock(status_code=200, text='not json')
        resp.json.side_effect = ValueError('bad')
        with mock.patch('myapp.utils.py.py_metrics.requests.get', return_value=resp):
            with self.assertRaises(PrometheusError):
                self.client.query('up')

    def test_query_non_vector_result_type_raises(self):
        payload = {'status': 'success', 'data': {'resultType': 'scalar', 'result': [1700000000, '1']}}
        with mock.patch('myapp.utils.py.py_metrics.requests.get', return_value=_resp(payload)):
            with self.assertRaises(PrometheusError):
                self.client.query('1')

    def test_query_connection_error_propagates(self):
        with mock.patch('myapp.utils.py.py_metrics.requests.get',
                        side_effect=requests.ConnectionError('refused')):
            with self.assertRaises(requests.ConnectionError):
                self.client.query('up')

    def test_query_range_parses_matrix(self):
        payload = {'status': 'success', 'data': {'resultType': 'matrix', 'result': [
            {'metric': {'instance': 'n1'}, 'values': [[1700000000, '1.5'], [1700000060, '2.5']]}
        ]}}
        with mock.patch('myapp.utils.py.py_metrics.requests.get', return_value=_resp(payload)) as get:
            series = self.client.query_range('up', 1700000000, 1700000120, '1m')
        self.assertEqual(series[0]['values'], [(1700000000.0, 1.5), (1700000060.0, 2.5)])
        self.assertEqual(get.call_args[0][0], 'http://prometheus.monitoring:9090/api/v1/query_range')

    def test_missing_host_raises(self):
        with mock.patch.dict(conf, {'PROMETHEUS': ''}):
            with self.assertRaises(PrometheusError):
                PrometheusClient()


class TestQueryBuilders(unittest.TestCase):

    def test_machine_queries_cover_all_resources(self):
        queries = machine_queries('10.0.0.1')
        joined = '\n'.join(queries.values())
        for metric in ('node_cpu_seconds_total', 'node_memory_MemAvailable_bytes', 'node_network_receive_bytes_total',
                       'node_disk_read_bytes_total', 'node_infiniband_port_data_received_bytes_total',
                       'DCGM_FI_DEV_GPU_UTIL', 'DCGM_FI_DEV_FB_USED', 'npu_chip_info_utilization',
                       'npu_chip_info_used_memory'):
            self.assertIn(metric, joined)
        for expr in queries.values():
            self.assertIn('instance=~".*10\\\\.0\\\\.0\\\\.1.*"', expr)
        # 无过滤时不应出现空花括号或残留逗号
        base = machine_queries()
        for expr in base.values():
            self.assertNotIn('{}', expr)
            self.assertNotIn('{,', expr)

    def test_pod_queries_labels(self):
        queries = pod_queries(namespace='pipeline', pod='train-')
        for expr in queries.values():
            self.assertIn('namespace="pipeline"', expr)
        self.assertIn('container!="POD"', queries['cpu_cores'])
        self.assertIn('container_memory_working_set_bytes', queries['memory_bytes'])
        self.assertIn('DCGM_FI_DEV_GPU_UTIL', queries['gpu_util'])
        self.assertIn('npu_chip_info_utilization', queries['npu_util'])
        self.assertIn('pod_name=~".*train-.*"', queries['npu_util'])
        self.assertIn('container_network_receive_bytes_total', queries['net_rx_bytes'])

    def test_inference_queries(self):
        queries = inference_queries('service', 'llm')
        self.assertIn('istio_requests_total', queries['qps'])
        self.assertIn('istio_request_bytes_sum', queries['request_bytes_per_sec'])
        self.assertIn('destination_service_namespace="service"', queries['qps'])
        self.assertIn('destination_workload=~".*llm.*"', queries['qps'])
        resource = view_monitor.inference_resource_queries('llm-svc', 'service')
        joined = '\n'.join(resource.values())
        for metric in ('DCGM_FI_DEV_GPU_UTIL', 'npu_chip_info_utilization', 'npu_chip_info_used_memory',
                       'vGPUPodsDeviceAllocated', 'vGPUMemoryPercentage'):
            self.assertIn(metric, joined)


class FakePrometheus:
    def __init__(self, mapping):
        self.mapping = mapping

    def query(self, expr):
        for fragment, rows in self.mapping.items():
            if fragment in expr:
                return rows
        return []


class TestMonitorRows(unittest.TestCase):

    def test_machine_rows_merge_and_sort(self):
        fake = FakePrometheus({
            'node_cpu_seconds_total': [
                {'metric': {'instance': '10.0.0.2:9100'}, 'value': 33.333},
                {'metric': {'instance': '10.0.0.1:9100'}, 'value': 12.345},
            ],
            'npu_chip_info_utilization': [{'metric': {'instance': '10.0.0.1:9100'}, 'value': 55.5}],
            'DCGM_FI_DEV_GPU_UTIL': [{'metric': {'instance': '10.0.0.1:9100'}, 'value': 80}],
        })
        result = _machine_rows(fake, '')
        instances = [n['instance'] for n in result['nodes']]
        self.assertEqual(instances, ['10.0.0.1:9100', '10.0.0.2:9100'])
        node = result['nodes'][0]
        self.assertEqual(node['cpu_usage'], 12.35)
        self.assertEqual(node['npu_util'], 55.5)
        self.assertEqual(node['gpu_util'], 80.0)
        self.assertNotIn('ib_rx_bytes', node)  # 无数据的指标不伪造
        self.assertIn('queries', result)

    def test_pod_rows_merge_npu_by_pod_name(self):
        fake = FakePrometheus({
            'container_cpu_usage_seconds_total': [{'metric': {'namespace': 'pipeline', 'pod': 'train-0'}, 'value': 1.5}],
            'container_memory_working_set_bytes': [{'metric': {'namespace': 'pipeline', 'pod': 'train-0'}, 'value': 1024}],
            'DCGM_FI_DEV_GPU_UTIL': [{'metric': {'namespace': 'pipeline', 'pod': 'train-0'}, 'value': 66}],
            'npu_chip_info_utilization': [{'metric': {'namespace': 'pipeline', 'pod_name': 'train-0'}, 'value': 44}],
        })
        result = _pod_rows(fake, 'pipeline', '')
        self.assertEqual(len(result['pods']), 1)
        pod = result['pods'][0]
        self.assertEqual(pod['namespace'], 'pipeline')
        self.assertEqual(pod['pod'], 'train-0')
        self.assertEqual(pod['cpu_cores'], 1.5)
        self.assertEqual(pod['memory_bytes'], 1024.0)
        self.assertEqual(pod['gpu_util'], 66.0)
        self.assertEqual(pod['npu_util'], 44.0)

    def test_inference_rows_with_resources(self):
        fake = FakePrometheus({
            'istio_requests_total': [{'metric': {'destination_workload': 'llm-svc'}, 'value': 2.5}],
            'istio_request_bytes_sum': [{'metric': {'destination_workload': 'llm-svc'}, 'value': 100}],
            'istio_response_bytes_sum': [{'metric': {'destination_workload': 'llm-svc'}, 'value': 200}],
            'DCGM_FI_DEV_GPU_UTIL': [{'metric': {}, 'value': 70}],
            'vGPUPodsDeviceAllocated': [{'metric': {}, 'value': 4294967296}],
            'vGPUMemoryPercentage': [{'metric': {}, 'value': 0.5}],
        })
        result = _inference_rows(fake, 'service', '')
        self.assertEqual(len(result['services']), 1)
        service = result['services'][0]
        self.assertEqual(service['service'], 'llm-svc')
        self.assertEqual(service['qps'], 2.5)
        self.assertEqual(service['request_bytes_per_sec'], 100.0)
        self.assertEqual(service['response_bytes_per_sec'], 200.0)
        self.assertEqual(service['gpu_util'], 70.0)
        self.assertEqual(service['vgpu_allocated_bytes'], 4294967296.0)
        # vgpu_memory_percent 的 ×100 在 PromQL 里（Fake 不计算表达式原始值）
        self.assertEqual(service['vgpu_memory_percent'], 0.5)
        self.assertNotIn('npu_util', service)

    def test_view_endpoints_and_errors(self):
        client = mock.Mock()
        client.query.return_value = [{'metric': {'instance': '10.0.0.1:9100'}, 'value': 10}]
        with mock.patch.object(view_monitor, 'PrometheusClient', return_value=client):
            with app.test_request_context('/monitor/api/machine?instance=10.0.0.1'):
                resp = Monitor().machine()
        self.assertEqual(resp['status'], 0)
        self.assertEqual(resp['result']['nodes'][0]['instance'], '10.0.0.1:9100')

        client.query.side_effect = PrometheusError('Prometheus 不可达')
        with mock.patch.object(view_monitor, 'PrometheusClient', return_value=client):
            with app.test_request_context('/monitor/api/pod'):
                with self.assertRaises(PrometheusError):
                    Monitor().pod()

        with mock.patch.object(view_monitor, 'PrometheusClient', return_value=client):
            client.query.side_effect = None
            client.query.return_value = []
            with app.test_request_context('/monitor/api/inference'):
                resp = Monitor().inference()
        self.assertEqual(resp['result'], {'services': [], 'queries': inference_queries('service', '')})


class TestMonitorManifests(unittest.TestCase):

    def test_npu_dashboard_json(self):
        path = os.path.join(DASHBOARD_DIR, 'npu.json')
        with open(path, encoding='utf-8') as f:
            dash = json.load(f)
        self.assertEqual(dash['uid'], 'npu')
        exprs = [t['expr'] for p in dash['panels'] for t in p.get('targets', [])]
        self.assertTrue(any('npu_chip_info_utilization' in e for e in exprs))
        self.assertTrue(any('npu_chip_info_used_memory' in e for e in exprs))
        self.assertGreaterEqual(len(dash['panels']), 4)
        for panel in dash['panels']:
            self.assertEqual(panel['datasource']['type'], 'prometheus')

    def test_vgpu_exporter_manifests(self):
        files = {'README.md', 'values-hami.yaml', 'servicemonitor.yaml', 'recording-rules.yaml'}
        self.assertTrue(files <= set(os.listdir(VGPU_DIR)))
        with open(os.path.join(VGPU_DIR, 'recording-rules.yaml'), encoding='utf-8') as f:
            rules = f.read()
        self.assertIn('record: vGPUPodsDeviceAllocated', rules)
        self.assertIn('record: vGPUMemoryPercentage', rules)
        self.assertIn('vGPU_device_memory_usage_in_bytes', rules)
        self.assertIn('vGPU_device_memory_limit_in_bytes', rules)
        with open(os.path.join(VGPU_DIR, 'servicemonitor.yaml'), encoding='utf-8') as f:
            monitor_yaml = f.read()
        with open(os.path.join(VGPU_DIR, 'values-hami.yaml'), encoding='utf-8') as f:
            values_yaml = f.read()
        self.assertIn('kind: ServiceMonitor', monitor_yaml)
        self.assertIn('hami-device-plugin', monitor_yaml)
        self.assertIn('9394', monitor_yaml + values_yaml)


if __name__ == '__main__':
    unittest.main()
