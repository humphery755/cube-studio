"""L62-1 推理服务指标与模型指标可视化纯函数单测（Prometheus 查询/解析 + metric.json/CSV→echart）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_inference_metrics.py'
"""
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.utils import inference_metrics as metrics


def _service(**overrides):
    project = SimpleNamespace(service_namespace='service')
    data = {
        'id': 9,
        'name': 'svc-llm-v1',
        'namespace': 'service',
        'project': project,
        'model_name': 'llm',
        'model_version': 'v1',
    }
    data.update(overrides)
    return SimpleNamespace(**data)


class TestMetricQueries(unittest.TestCase):
    def test_service_metric_queries(self):
        queries = metrics.service_metric_queries(_service())
        for key in ('qps', 'throughput', 'latency_p95', 'gpu_utilization'):
            self.assertIn(key, queries)
        self.assertIn('destination_service_namespace="service"', queries['qps'])
        self.assertIn('destination_workload="svc-llm-v1"', queries['qps'])
        self.assertIn('DCGM_FI_DEV_GPU_UTIL', queries['gpu_utilization'])
        self.assertIn('pod=~"svc-llm-v1-.*"', queries['gpu_utilization'])

    def test_override_queries(self):
        queries = metrics.service_metric_queries(_service(), overrides={'custom_qps': 'sum(rate(x{a="%(name)s"}[1m]))'})
        self.assertEqual(queries['custom_qps'], 'sum(rate(x{a="svc-llm-v1"}[1m]))')
        self.assertIn('qps', queries)

    def test_bad_template_raises(self):
        with self.assertRaises(ValueError):
            metrics.service_metric_queries(_service(), overrides={'bad': 'x{a="%(missing)s"}'})


class TestPrometheusClient(unittest.TestCase):
    def _response(self, status=200, payload=None):
        resp = mock.MagicMock()
        resp.status_code = status
        resp.text = json.dumps(payload or {})
        resp.json.return_value = payload or {}
        return resp

    @mock.patch('myapp.utils.inference_metrics.requests.get')
    def test_query_success(self, mock_get):
        mock_get.return_value = self._response(payload={
            'status': 'success',
            'data': {'result': [{'metric': {}, 'value': [1700000000, '1.5']}]},
        })
        client = metrics.PrometheusClient('prometheus:9090')
        result = client.query('up')
        self.assertEqual(result, [{'metric': {}, 'value': [1700000000, '1.5']}])
        self.assertEqual(mock_get.call_args.kwargs['url'], 'http://prometheus:9090/api/v1/query')
        self.assertEqual(mock_get.call_args.kwargs['params'], {'query': 'up'})

    @mock.patch('myapp.utils.inference_metrics.requests.get')
    def test_connection_error_raises(self, mock_get):
        import requests
        mock_get.side_effect = requests.ConnectionError('refused')
        client = metrics.PrometheusClient('prometheus:9090')
        with self.assertRaises(metrics.PrometheusQueryError):
            client.query('up')

    @mock.patch('myapp.utils.inference_metrics.requests.get')
    def test_http_error_raises(self, mock_get):
        mock_get.return_value = self._response(status=500, payload={'status': 'error'})
        client = metrics.PrometheusClient('prometheus:9090')
        with self.assertRaises(metrics.PrometheusQueryError):
            client.query('up')

    @mock.patch('myapp.utils.inference_metrics.requests.get')
    def test_query_failed_status_raises(self, mock_get):
        mock_get.return_value = self._response(payload={'status': 'error', 'error': 'bad query'})
        client = metrics.PrometheusClient('prometheus:9090')
        with self.assertRaises(metrics.PrometheusQueryError):
            client.query('up')

    def test_host_required(self):
        with self.assertRaises(metrics.PrometheusQueryError):
            metrics.PrometheusClient('')


class TestAggregateAndCollect(unittest.TestCase):
    def test_aggregate_series(self):
        self.assertIsNone(metrics.aggregate_series([]))
        series = [{'value': [0, '1.5']}, {'value': [0, '2.5']}]
        self.assertEqual(metrics.aggregate_series(series), 4.0)
        self.assertIsNone(metrics.aggregate_series([{'value': [0, 'NaN']}]))
        with self.assertRaises(metrics.PrometheusQueryError):
            metrics.aggregate_series([{'bad': 1}])
        with self.assertRaises(metrics.PrometheusQueryError):
            metrics.aggregate_series([{'value': [0, 'abc']}])

    def test_collect_service_metrics(self):
        class FakeClient:
            def __init__(self):
                self.queries = []

            def query(self, expr):
                self.queries.append(expr)
                if 'histogram_quantile' in expr:
                    return []
                if 'istio_requests_total' in expr:
                    return [{'value': [0, '12.5']}]
                if 'istio_response_bytes_sum' in expr:
                    return [{'value': [0, '1024']}]
                return [{'value': [0, '55.5']}]

        client = FakeClient()
        result = metrics.collect_service_metrics(_service(), client=client)
        self.assertEqual(result['qps'], 12.5)
        self.assertEqual(result['throughput'], 1024.0)
        self.assertEqual(result['gpu_utilization'], 55.5)
        self.assertIsNone(result['latency_p95'])
        self.assertEqual(len(client.queries), 4)

    def test_collect_propagates_error(self):
        class BrokenClient:
            def query(self, expr):
                raise metrics.PrometheusQueryError('down')

        with self.assertRaises(metrics.PrometheusQueryError):
            metrics.collect_service_metrics(_service(), client=BrokenClient())


class TestModelMetricsParse(unittest.TestCase):
    def _option(self, item):
        self.assertEqual(item['groupContent']['type'], 'echart')
        return json.loads(item['groupContent']['value'])

    def test_empty(self):
        self.assertEqual(metrics.parse_metric_content(''), [])
        self.assertEqual(metrics.parse_metric_content(None), [])

    def test_csv_to_echart(self):
        content = 'epoch,loss,acc\n1,0.5,0.8\n2,0.3,0.9\n'
        items = metrics.parse_metric_content(content, metric_key='wf/node/metric')
        self.assertEqual(len(items), 1)
        option = self._option(items[0])
        self.assertEqual(option['xAxis']['data'], ['1', '2'])
        self.assertEqual([s['name'] for s in option['series']], ['loss', 'acc'])
        self.assertEqual(option['series'][0]['data'], [0.5, 0.3])
        self.assertEqual(option['series'][1]['data'], [0.8, 0.9])

    def test_json_series_dict(self):
        content = json.dumps({'epoch': [1, 2, 3], 'loss': [0.5, 0.3, 0.1], 'acc': [0.6, 0.8, 0.9]})
        items = metrics.parse_metric_content(content)
        option = self._option(items[0])
        self.assertEqual(option['xAxis']['data'], ['1', '2', '3'])
        self.assertEqual([s['name'] for s in option['series']], ['loss', 'acc'])

    def test_json_rows(self):
        content = json.dumps([{'step': 1, 'loss': 0.5}, {'step': 2, 'loss': 0.3}])
        option = self._option(metrics.parse_metric_content(content)[0])
        self.assertEqual(option['xAxis']['data'], ['1', '2'])
        self.assertEqual(option['series'][0]['data'], [0.5, 0.3])

    def test_json_scalar_bars(self):
        content = json.dumps({'accuracy': 0.91, 'f1': 0.88})
        option = self._option(metrics.parse_metric_content(content)[0])
        self.assertEqual(option['xAxis']['data'], ['accuracy', 'f1'])
        self.assertEqual(option['series'][0]['type'], 'bar')

    def test_raw_echart_option_passthrough(self):
        content = json.dumps({'xAxis': {'type': 'category', 'data': ['a']},
                              'series': [{'type': 'line', 'data': [1]}]})
        items = metrics.parse_metric_content(content)
        self.assertEqual(items[0]['groupContent']['value'], content)

    def test_metric_json_list_format_with_file_loader(self):
        content = json.dumps([
            {'metric_type': 'text', 'describe': '说明', 'text': '训练完成'},
            {'metric_type': 'echart-line', 'describe': '曲线', 'file_path': 'metrics.csv'},
        ])
        loader = lambda path: 'epoch,loss\n1,0.5\n2,0.2\n' if path == 'metrics.csv' else ''
        items = metrics.parse_metric_content(content, file_loader=loader)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['groupContent']['type'], 'text')
        self.assertEqual(items[0]['groupContent']['value'], '训练完成')
        self.assertEqual(items[1]['groupName'], '曲线')
        option = json.loads(items[1]['groupContent']['value'])
        self.assertEqual(option['series'][0]['data'], [0.5, 0.2])

    def test_metric_json_list_file_without_loader_explicit(self):
        content = json.dumps([{'metric_type': 'echart-line', 'describe': '曲线', 'file_path': 'metrics.csv'}])
        items = metrics.parse_metric_content(content)
        self.assertEqual(items[0]['groupContent']['type'], 'text')
        self.assertIn('未提供文件读取器', items[0]['groupContent']['value'])

    def test_invalid_content_explicit_error(self):
        items = metrics.parse_metric_content('not-json-not-csv{', metric_key='wf/node/metric')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['groupContent']['type'], 'text')
        self.assertIn('解析失败', items[0]['groupContent']['value'])
        self.assertIn('wf/node/metric', items[0]['groupContent']['value'])

    def test_rows_without_numeric_columns_raises(self):
        with self.assertRaises(ValueError):
            metrics.build_echart_from_rows([{'name': 'a', 'kind': 'b'}])


if __name__ == '__main__':
    unittest.main()
