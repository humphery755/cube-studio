#!/usr/bin/env python3
"""数据大屏 Superset 看板初始化（幂等）：平台 MySQL 数据源 -> 数据集 -> 图表 -> 仪表盘 -> Embed 配置。

使用 Superset REST API（/api/v1/...）创建/补齐大屏所需资产，并输出平台 config 需要的
SUPERSET_DASHBOARDS（widget_id -> 嵌入仪表盘 uuid）与 SUPERSET_DATASET_IDS（表名 -> 数据集 id）。
用法见同目录 README.md；任何 HTTP 非 2xx 显式报错，不静默跳过。
"""
import argparse
import json
import sys

import requests

# 与 myapp/utils/py/py_dashboard.py:WIDGETS 的 widget_id/dataset(表名) 对齐
WIDGET_DEFS = {
    'workflow_stats': {
        'title': '任务统计', 'table': 'workflow',
        'charts': [
            {'name': '任务总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': '任务按状态分布', 'viz_type': 'table', 'groupby': ['status'], 'metrics': ['count']},
            {'name': '任务按用户分布', 'viz_type': 'table', 'groupby': ['username'], 'metrics': ['count']},
        ],
    },
    'pipeline_stats': {
        'title': '训练任务流分布', 'table': 'pipeline',
        'charts': [
            {'name': '训练任务流总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': '训练任务流按项目组分布', 'viz_type': 'table', 'groupby': ['project_id'], 'metrics': ['count']},
        ],
    },
    'etl_stats': {
        'title': 'ETL 任务流分布', 'table': 'etl_pipeline',
        'charts': [
            {'name': 'ETL 任务流总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': 'ETL 任务流按引擎分布', 'viz_type': 'table', 'groupby': ['workflow'], 'metrics': ['count']},
        ],
    },
    'dataset_stats': {
        'title': '数据集统计', 'table': 'dataset',
        'charts': [
            {'name': '数据集总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': '数据集按来源分布', 'viz_type': 'table', 'groupby': ['source_type'], 'metrics': ['count']},
        ],
    },
    'model_stats': {
        'title': '训练模型统计', 'table': 'model',
        'charts': [
            {'name': '训练模型总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': '训练模型按框架分布', 'viz_type': 'table', 'groupby': ['framework'], 'metrics': ['count']},
        ],
    },
    'inference_stats': {
        'title': '推理服务状态', 'table': 'inferenceservice',
        'charts': [
            {'name': '推理服务总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': '推理服务按状态分布', 'viz_type': 'table', 'groupby': ['model_status'], 'metrics': ['count']},
        ],
    },
    'sqllab_stats': {
        'title': 'SQL 查询统计', 'table': 'sqlab_query',
        'charts': [
            {'name': 'SQL 查询总数', 'viz_type': 'big_number_total', 'metric': 'count'},
            {'name': 'SQL 查询按状态分布', 'viz_type': 'table', 'groupby': ['status'], 'metrics': ['count']},
        ],
    },
}


class SupersetApi:
    def __init__(self, base_url, timeout=30):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.session = requests.Session()
        self.token = None

    def request(self, method, path, params=None, payload=None, auth=True):
        headers = {'Authorization': 'Bearer %s' % self.token} if auth and self.token else {}
        resp = self.session.request(method, self.base_url + path, params=params, json=payload,
                                    headers=headers, timeout=self.timeout)
        if resp.status_code not in (200, 201):
            raise RuntimeError('Superset %s %s 返回 %s: %s' % (method, path, resp.status_code, resp.text[:500]))
        return resp.json()

    def login(self, username, password):
        data = self.request('POST', '/api/v1/security/login',
                            payload={'username': username, 'password': password, 'provider': 'db', 'refresh': False},
                            auth=False)
        if not data.get('access_token'):
            raise RuntimeError('Superset 登录响应缺少 access_token')
        self.token = data['access_token']
        return self.token


def build_chart_params(dataset_id, chart_def):
    """图表 params（Superset 以 JSON 字符串存 params）：big_number_total 计数 / table 分组计数。"""
    params = {'datasource': '%s__table' % dataset_id, 'viz_type': chart_def['viz_type']}
    if chart_def['viz_type'] == 'big_number_total':
        params.update({'metric': chart_def.get('metric', 'count'), 'y_axis_format': 'SMART_NUMBER'})
    else:
        params.update({
            'groupby': chart_def.get('groupby', []),
            'metrics': chart_def.get('metrics', ['count']),
            'percent_metrics': [],
            'order_desc': True,
            'row_limit': 50,
        })
    return params


def build_position_json(chart_ids):
    """Superset v2 position_json：一行一图（GRID -> ROW -> CHART）。"""
    position = {
        'DASHBOARD_VERSION_KEY': 'v2',
        'ROOT_ID': {'type': 'ROOT', 'id': 'ROOT_ID', 'children': ['GRID_ID']},
        'GRID_ID': {'type': 'GRID', 'id': 'GRID_ID', 'children': [], 'parents': ['ROOT_ID']},
        'HEADER_ID': {'type': 'HEADER', 'id': 'HEADER_ID', 'meta': {'text': ''}, 'children': []},
    }
    for index, chart_id in enumerate(chart_ids):
        row_id = 'ROW-%d' % index
        chart_key = 'CHART-%s' % chart_id
        position['GRID_ID']['children'].append(row_id)
        position[row_id] = {
            'type': 'ROW', 'id': row_id, 'children': [chart_key],
            'parents': ['ROOT_ID', 'GRID_ID'], 'meta': {'background': 'BACKGROUND_TRANSPARENT'},
        }
        position[chart_key] = {
            'type': 'CHART', 'id': chart_key, 'children': [],
            'parents': ['ROOT_ID', 'GRID_ID', row_id],
            'meta': {'width': 6, 'height': 50, 'chartId': chart_id},
        }
    return json.dumps(position)


def _list(api, path):
    data = api.request('GET', path)
    return data.get('result') or []


def ensure_database(api, database_name, sqlalchemy_uri):
    for item in _list(api, '/api/v1/database/'):
        if item.get('database_name') == database_name:
            return item['id']
    data = api.request('POST', '/api/v1/database/', payload={
        'database_name': database_name,
        'sqlalchemy_uri': sqlalchemy_uri,
        'expose_in_sqllab': False,
        'allow_dml': False,
        'allow_ctas': False,
        'allow_cvas': False,
        'allow_file_upload': False,
    })
    return data['id']


def ensure_dataset(api, database_id, table_name):
    for item in _list(api, '/api/v1/dataset/'):
        db_info = item.get('database') or {}
        if item.get('table_name') == table_name and db_info.get('id') == database_id:
            return item['id']
    data = api.request('POST', '/api/v1/dataset/', payload={'database': database_id, 'table_name': table_name})
    return data['id']


def ensure_dashboard(api, slug, title):
    for item in _list(api, '/api/v1/dashboard/'):
        if item.get('slug') == slug:
            return item['id']
    data = api.request('POST', '/api/v1/dashboard/', payload={'dashboard_title': title, 'slug': slug})
    return data['id']


def ensure_chart(api, chart_def, dataset_id, dashboard_id):
    for item in _list(api, '/api/v1/chart/'):
        if item.get('slice_name') == chart_def['name']:
            chart_id = item['id']
            api.request('PUT', '/api/v1/chart/%s' % chart_id, payload={'dashboards': [dashboard_id]})
            return chart_id
    data = api.request('POST', '/api/v1/chart/', payload={
        'slice_name': chart_def['name'],
        'viz_type': chart_def['viz_type'],
        'datasource_id': dataset_id,
        'datasource_type': 'table',
        'params': json.dumps(build_chart_params(dataset_id, chart_def)),
        'dashboards': [dashboard_id],
    })
    return data['id']


def ensure_embedded(api, dashboard_id, allowed_domains):
    """POST /api/v1/dashboard/<id>/embedded -> result.uuid（嵌入仪表盘 id，guest token 的 resource id）。"""
    data = api.request('POST', '/api/v1/dashboard/%s/embedded' % dashboard_id,
                       payload={'allowed_domains': allowed_domains})
    uuid = (data.get('result') or {}).get('uuid')
    if not uuid:
        raise RuntimeError('Superset embedded 配置响应缺少 result.uuid: %s' % dashboard_id)
    return uuid


def provision(api, database_name, sqlalchemy_uri, allowed_domains):
    database_id = ensure_database(api, database_name, sqlalchemy_uri)
    widget_uuids, dataset_ids = {}, {}
    for widget_id, widget in WIDGET_DEFS.items():
        table = widget['table']
        dataset_id = ensure_dataset(api, database_id, table)
        dataset_ids[table] = dataset_id
        dashboard_id = ensure_dashboard(api, 'cube-studio-%s' % widget_id.replace('_', '-'), widget['title'])
        chart_ids = [ensure_chart(api, chart_def, dataset_id, dashboard_id) for chart_def in widget['charts']]
        api.request('PUT', '/api/v1/dashboard/%s' % dashboard_id, payload={
            'dashboard_title': widget['title'],
            'position_json': build_position_json(chart_ids),
            'published': True,
        })
        widget_uuids[widget_id] = ensure_embedded(api, dashboard_id, allowed_domains)
    return {'widgets': widget_uuids, 'datasets': dataset_ids}


def main(argv=None):
    parser = argparse.ArgumentParser(description='CubeStudio 数据大屏 Superset 看板初始化')
    parser.add_argument('--superset-url', required=True)
    parser.add_argument('--username', required=True)
    parser.add_argument('--password', required=True)
    parser.add_argument('--platform-db-name', default='cube-studio')
    parser.add_argument('--platform-db-uri', required=True)
    parser.add_argument('--allowed-origin', action='append', required=True,
                        help='允许嵌入的平台前端 origin，可多次指定')
    parser.add_argument('--output', default='', help='输出映射 JSON 文件路径（默认仅打印）')
    args = parser.parse_args(argv)

    api = SupersetApi(args.superset_url)
    api.login(args.username, args.password)
    result = provision(api, args.platform_db_name, args.platform_db_uri, args.allowed_origin)
    output = {
        'SUPERSET_DASHBOARDS': result['widgets'],
        'SUPERSET_DATASET_IDS': result['datasets'],
    }
    text = json.dumps(output, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
