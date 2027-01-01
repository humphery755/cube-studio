"""Prometheus HTTP API 客户端（/api/v1/query 瞬时查询、/api/v1/query_range 区间查询）。

不复用既有 utils/py/py_prometheus.py（其吞异常且存在变量覆盖缺陷，保持原样不动）。
Prometheus 返回非 200、status != success、非法 JSON、结果类型不符、超时/连接失败一律显式抛错
（PrometheusError 或透传 requests 异常）——系统错误快速失败，不静默返回空数据。
"""
import requests

from myapp import app

conf = app.config


class PrometheusError(RuntimeError):
    """Prometheus 查询错误（HTTP 非 200 / status 非 success / 响应非法）。"""

    def __init__(self, message, status=None, body=None):
        super(PrometheusError, self).__init__(message)
        self.status = status
        self.body = body


def _to_float(value, expr):
    try:
        return float(value)
    except (TypeError, ValueError):
        raise PrometheusError('Prometheus 指标值无法解析（expr=%s）: %r' % (expr, value))


class PrometheusClient:
    def __init__(self, host=None, timeout=None):
        host = (host if host is not None else conf.get('PROMETHEUS', '')).strip()
        if not host:
            raise PrometheusError('未配置 PROMETHEUS 地址，无法查询监控指标')
        self.base_url = host.rstrip('/') if '://' in host else 'http://%s' % host.rstrip('/')
        self.timeout = float(timeout if timeout is not None else conf.get('PROMETHEUS_TIMEOUT', 10))

    def _request(self, path, params):
        resp = requests.get(self.base_url + path, params=params, timeout=self.timeout)
        if resp.status_code != 200:
            raise PrometheusError('Prometheus %s 返回 %s' % (path, resp.status_code),
                                  status=resp.status_code, body=resp.text[:500])
        try:
            data = resp.json()
        except ValueError as e:
            raise PrometheusError('Prometheus %s 响应不是合法 JSON（%s）' % (path, e))
        if not isinstance(data, dict) or data.get('status') != 'success':
            error = data.get('error') if isinstance(data, dict) else data
            raise PrometheusError('Prometheus %s 查询失败: %s' % (path, error))
        return data

    def query(self, expr):
        """瞬时查询：返回 [{'metric': {...}, 'value': float}]（仅 vector）。"""
        data = self._request('/api/v1/query', {'query': expr})
        result_type = (data.get('data') or {}).get('resultType')
        if result_type != 'vector':
            raise PrometheusError('Prometheus query 返回类型非 vector: %s（expr=%s）' % (result_type, expr))
        vector = []
        for item in (data['data'].get('result') or []):
            value = (item.get('value') or [None, None])[1]
            vector.append({'metric': item.get('metric') or {}, 'value': _to_float(value, expr)})
        return vector

    def query_range(self, expr, start, end, step='1m'):
        """区间查询：返回 [{'metric': {...}, 'values': [(timestamp, float), ...]}]（仅 matrix）。"""
        data = self._request('/api/v1/query_range',
                             {'query': expr, 'start': start, 'end': end, 'step': step})
        result_type = (data.get('data') or {}).get('resultType')
        if result_type != 'matrix':
            raise PrometheusError('Prometheus query_range 返回类型非 matrix: %s（expr=%s）' % (result_type, expr))
        series = []
        for item in (data['data'].get('result') or []):
            values = [(float(ts), _to_float(value, expr)) for ts, value in (item.get('values') or [])]
            series.append({'metric': item.get('metric') or {}, 'values': values})
        return series
