"""推理服务指标与模型指标可视化（L62-1）。

选型说明：
- 推理服务运行时指标（QPS/吞吐/延迟/GPU 利用率）从已有 Prometheus 查询（Istio 请求指标 + DCGM
  GPU 指标，与平台 py_prometheus/整体资源同源），不自研采集；查询客户端严格失败上抛。
- 模型指标可视化直接消费 Workflow artifact `/metric.json`（JSON 或 CSV 数据），产出与
  `view_workflow.metric_render_items` 同形的 echart 渲染项，复用既有前端 echart 渲染链路，
  不重写图表组件。
"""
import csv
import io
import json
import math

import requests
from flask_babel import gettext as __

from myapp import conf


class PrometheusQueryError(RuntimeError):
    """Prometheus 不可达/返回异常（系统错误，必须上抛，不静默降级）。"""


class PrometheusClient(object):
    """严格 Prometheus HTTP API 客户端（query / query_range）。

    host 形如 `prometheus-k8s.monitoring:9090`（可带 http(s)://）；连接失败、HTTP 非 2xx、
    返回 status != success 一律抛 PrometheusQueryError。
    """

    def __init__(self, host, timeout=10):
        if not host:
            raise PrometheusQueryError('未配置 PROMETHEUS 地址')
        self.host = host
        self.timeout = timeout
        base = host if '://' in host else 'http://%s' % host
        self.base = base.rstrip('/')

    def _get(self, path, params):
        url = self.base + path
        try:
            response = requests.get(url=url, params=params, timeout=self.timeout)
        except requests.RequestException as e:
            raise PrometheusQueryError(__('Prometheus 请求失败（%s）：%s') % (url, e)) from e
        if response.status_code >= 400:
            raise PrometheusQueryError(__('Prometheus 返回 HTTP %s：%s') % (response.status_code, response.text[:200]))
        try:
            payload = response.json()
        except ValueError as e:
            raise PrometheusQueryError(__('Prometheus 返回内容不是合法 JSON：%s') % e) from e
        if payload.get('status') != 'success':
            raise PrometheusQueryError(__('Prometheus 查询失败：%s') % payload.get('error', payload))
        data = payload.get('data') or {}
        result = data.get('result')
        if not isinstance(result, list):
            raise PrometheusQueryError(__('Prometheus 返回 data.result 结构异常：%r') % (result,))
        return result

    def query(self, expr):
        return self._get('/api/v1/query', {'query': expr})

    def query_range(self, expr, start, end, step='1m'):
        return self._get('/api/v1/query_range', {
            'query': expr, 'start': start, 'end': end, 'step': step,
        })


DEFAULT_METRIC_QUERIES = {
    'qps': 'sum(rate(istio_requests_total{destination_service_namespace="%(namespace)s",destination_workload="%(name)s"}[1m]))',
    'throughput': 'sum(rate(istio_response_bytes_sum{destination_service_namespace="%(namespace)s",destination_workload="%(name)s"}[1m]))',
    'latency_p95': 'histogram_quantile(0.95, sum(rate(istio_request_duration_milliseconds_bucket{destination_service_namespace="%(namespace)s",destination_workload="%(name)s"}[1m])) by (le))',
    'gpu_utilization': 'avg(DCGM_FI_DEV_GPU_UTIL{namespace="%(namespace)s",pod=~"%(name)s-.*"})',
}


def service_metric_queries(service, overrides=None):
    """按服务生成 Prometheus 查询（配置 INFERENCE_METRIC_QUERIES 可覆盖模板/新增指标）。"""
    namespace = getattr(service, 'namespace', '') or service.project.service_namespace
    context = {
        'namespace': namespace,
        'name': service.name,
        'id': getattr(service, 'id', ''),
        'model_name': getattr(service, 'model_name', ''),
        'model_version': getattr(service, 'model_version', ''),
    }
    templates = dict(DEFAULT_METRIC_QUERIES)
    configured = conf.get('INFERENCE_METRIC_QUERIES') or {}
    if configured:
        templates.update(configured)
    if overrides:
        templates.update(overrides)
    queries = {}
    for key, template in templates.items():
        try:
            queries[key] = template % context
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(__('指标查询模板 %s 格式化失败：%s') % (key, e))
    return queries


def _parse_value(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError) as e:
        raise PrometheusQueryError(__('Prometheus 指标值不是数字：%r') % (raw,)) from e
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def aggregate_series(series):
    """瞬时向量结果聚合为单个数值（空/NaN 返回 None）。"""
    if not series:
        return None
    values = []
    for item in series:
        try:
            raw = item['value'][1]
        except (KeyError, IndexError, TypeError) as e:
            raise PrometheusQueryError(__('Prometheus 指标结果结构异常：%r') % (item,)) from e
        value = _parse_value(raw)
        if value is not None:
            values.append(value)
    if not values:
        return None
    return sum(values)


def collect_service_metrics(service, prometheus_host=None, client=None, overrides=None):
    """查询服务 QPS/吞吐/p95 延迟/GPU 使用率；Prometheus 不可达抛 PrometheusQueryError。"""
    if client is None:
        host = prometheus_host or conf.get('PROMETHEUS', 'prometheus-k8s.monitoring:9090')
        client = PrometheusClient(host)
    queries = service_metric_queries(service, overrides=overrides)
    result = {}
    for key, expr in queries.items():
        series = client.query(expr)
        agg = aggregate_series(series)
        if agg is None:
            # 无流量时 Istio/DCGM 无时间序列属业务常态；延迟分位无样本返回 null
            result[key] = None if key.startswith('latency') else 0.0
        else:
            result[key] = round(agg, 4)
    return result


# ---------------- 模型指标可视化（metric.json / CSV → echart） ----------------

def build_echart_option(x_values, series_map, title='模型指标'):
    return {
        'title': {'text': title},
        'tooltip': {'trigger': 'axis'},
        'legend': {'data': list(series_map.keys())},
        'xAxis': {'type': 'category', 'data': [str(x) for x in x_values]},
        'yAxis': {'type': 'value'},
        'series': [
            {'name': name, 'type': 'line', 'data': values}
            for name, values in series_map.items()
        ],
    }


def _is_number(value):
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return not (isinstance(value, float) and (math.isnan(value) or math.isinf(value)))
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def _to_number(value):
    if isinstance(value, (int, float)):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return int(number) if number.is_integer() and isinstance(value, str) and '.' not in value else number


def build_echart_from_rows(rows, title='模型指标'):
    """行记录（list[dict]）→ 折线 echart option：数值列作为 series，首个非数值列（或序号）作为 x 轴。"""
    if not rows or not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(__('模型指标行数据必须是对象数组'))
    columns = []
    for row in rows:
        for key in row.keys():
            if key not in columns:
                columns.append(key)
    numeric_columns = []
    category_column = ''
    for column in columns:
        values = [row.get(column) for row in rows]
        if all(_is_number(v) for v in values if v is not None) and any(v is not None for v in values):
            numeric_columns.append(column)
        elif not category_column:
            category_column = column
    if not category_column and len(columns) > 1:
        # 表头首列通常是 epoch/step/时间等横轴（即使取值是数字）
        category_column = columns[0]
        if category_column in numeric_columns:
            numeric_columns.remove(category_column)
    if not numeric_columns:
        raise ValueError(__('模型指标数据中没有可绘制的数值列'))
    if category_column:
        x_values = [row.get(category_column, index + 1) for index, row in enumerate(rows)]
    else:
        x_values = list(range(1, len(rows) + 1))
    series_map = {
        column: [_to_number(row.get(column)) for row in rows]
        for column in numeric_columns
    }
    return build_echart_option(x_values, series_map, title=title)


def build_echart_from_dict(data, title='模型指标'):
    """字典指标 → echart option。

    - `{"epoch": [...], "loss": [...], "acc": [...]}`（值为等长数组）→ 折线图，
      epoch/step/x 作为横轴；
    - `{"accuracy": 0.9, "loss": 0.1}`（值为标量数字）→ 柱状图。
    """
    if not isinstance(data, dict) or not data:
        raise ValueError(__('模型指标 JSON 对象不能为空'))
    list_keys = [k for k, v in data.items() if isinstance(v, list)]
    if list_keys:
        lengths = {len(data[k]) for k in list_keys}
        if len(lengths) != 1:
            raise ValueError(__('模型指标数组长度不一致：%s') % sorted(lengths))
        x_key = next((k for k in ('epoch', 'step', 'x', 'iter') if k in list_keys), None)
        if x_key:
            x_values = data[x_key]
        else:
            x_values = list(range(1, lengths.pop() + 1))
        series_map = {}
        for key in list_keys:
            if key == x_key:
                continue
            if not all(_is_number(v) for v in data[key] if v is not None):
                continue
            series_map[key] = [_to_number(v) for v in data[key]]
        if not series_map:
            raise ValueError(__('模型指标数组中没有可绘制的数值序列'))
        return build_echart_option(x_values, series_map, title=title)
    scalar_keys = [k for k, v in data.items() if _is_number(v)]
    if not scalar_keys:
        raise ValueError(__('模型指标 JSON 对象中没有数值字段'))
    return {
        'title': {'text': title},
        'tooltip': {},
        'xAxis': {'type': 'category', 'data': scalar_keys},
        'yAxis': {'type': 'value'},
        'series': [{'type': 'bar', 'name': title, 'data': [_to_number(data[k]) for k in scalar_keys]}],
    }


def parse_csv_metrics(content, title='模型指标'):
    reader = csv.DictReader(io.StringIO(content.strip()))
    if not reader.fieldnames:
        raise ValueError(__('CSV 指标缺少表头'))
    rows = [row for row in reader if any((v or '').strip() for v in row.values())]
    if not rows:
        raise ValueError(__('CSV 指标缺少数据行'))
    return build_echart_from_rows(rows, title=title)


def _echart_item(option_or_content, title='模型指标'):
    value = option_or_content if isinstance(option_or_content, str) else json.dumps(option_or_content, ensure_ascii=False)
    return {'groupName': title, 'groupContent': {'type': 'echart', 'value': value}}


def _text_item(message, title='模型指标'):
    return {'groupName': title, 'groupContent': {'type': 'text', 'value': message}}


def _parse_metric_json_list(items, title, file_loader):
    """官方 doc metric.json 数组格式（metric_type/describe/...）→ 渲染项列表。"""
    results = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not item.get('metric_type'):
            raise ValueError(__('metric.json 第 %s 项缺少 metric_type') % (index + 1))
        metric_type = str(item['metric_type'])
        describe = item.get('describe') or title
        if metric_type == 'text':
            results.append({'groupName': describe, 'groupContent': {'type': 'text', 'value': item.get('text', '')}})
        elif metric_type == 'html':
            results.append({'groupName': describe, 'groupContent': {'type': 'html', 'value': item.get('html', '')}})
        elif metric_type in ('image', 'iframe'):
            results.append({'groupName': describe, 'groupContent': {'type': metric_type, 'value': item}})
        elif metric_type.startswith('echart'):
            option = item.get('option') or item.get('echart')
            if option is not None:
                results.append(_echart_item(option, title=describe))
                continue
            file_path = item.get('file_path', '')
            if not file_path:
                results.append(_text_item(__('指标 %s 缺少 echart option 或 file_path') % describe, title=describe))
                continue
            if not file_loader:
                results.append(_text_item(__('指标 %s 依赖 file_path=%s，但未提供文件读取器') % (describe, file_path),
                                          title=describe))
                continue
            file_content = file_loader(file_path)
            chart_kind = metric_type.replace('echart-', '')
            if chart_kind in ('tree', 'sunburst') or file_content.lstrip().startswith('{'):
                data = json.loads(file_content)
                option = {'title': {'text': describe}, 'series': [{'type': chart_kind, 'data': data}]}
            else:
                option = parse_csv_metrics(file_content, title=describe)
            results.append(_echart_item(option, title=describe))
        elif metric_type == 'table':
            file_path = item.get('file_path', '')
            if not file_path:
                results.append(_text_item(__('指标 %s 缺少 file_path') % describe, title=describe))
            elif not file_loader:
                results.append(_text_item(__('指标 %s 依赖 file_path=%s，但未提供文件读取器') % (describe, file_path),
                                          title=describe))
            else:
                results.append({'groupName': describe,
                                'groupContent': {'type': 'table', 'value': file_loader(file_path)}})
        else:
            results.append(_text_item(__('不支持的 metric_type：%s') % metric_type, title=describe))
    return results


def parse_metric_content(content, metric_key='', title='模型指标', file_loader=None):
    """解析模型指标内容（JSON / CSV）→ 与 metric_render_items 同形的渲染项列表。

    - JSON 文档 metric.json 数组（metric_type）→ 逐项渲染；
    - JSON 序列字典/行记录/echart option → echart；
    - CSV（首行表头，数值列折线）→ echart；
    - 空内容 → []；无法解析 → 显式错误项（不静默回退示例）。
    """
    if content is None or (isinstance(content, str) and not content.strip()):
        return []
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        data = None
    else:
        if isinstance(data, list) and data and all(isinstance(x, dict) and x.get('metric_type') for x in data):
            try:
                return _parse_metric_json_list(data, title, file_loader)
            except ValueError as e:
                return [_text_item(__('模型指标解析失败（%s），metric 路径: %s') % (e, metric_key), title=title)]
        if isinstance(data, dict):
            try:
                if 'series' in data or 'xAxis' in data:
                    return [_echart_item(content, title=title)]
                return [_echart_item(build_echart_from_dict(data, title=title), title=title)]
            except ValueError as e:
                return [_text_item(__('模型指标解析失败（%s），metric 路径: %s') % (e, metric_key), title=title)]
        if isinstance(data, list):
            try:
                return [_echart_item(build_echart_from_rows(data, title=title), title=title)]
            except ValueError as e:
                return [_text_item(__('模型指标解析失败（%s），metric 路径: %s') % (e, metric_key), title=title)]
    # 非 JSON：按 CSV 尝试
    try:
        return [_echart_item(parse_csv_metrics(content, title=title), title=title)]
    except (ValueError, csv.Error) as e:
        return [_text_item(__('模型指标解析失败（%s），metric 路径: %s') % (e, metric_key), title=title)]
