"""WP-B1 计量：OpenCost 客户端（allocation 查询/归一化）+ metering 聚合 + 部署清单静态守卫。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_billing_opencost.py'
"""
import datetime
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import requests
import yaml

from myapp import conf
from myapp.exceptions import MyappException
from myapp.utils.billing import metering, opencost

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BASE_CONF = {'OPENCOST_API_URL': 'http://opencost.opencost.svc:9003', 'OPENCOST_API_TOKEN': ''}


def _alloc(name='dev/pipeline/p1', pod='p1', labels=None, **kw):
    allocation = {
        'name': name,
        'window': {'start': '2026-11-14T16:00:00Z', 'end': '2026-11-15T16:00:00Z'},
        'properties': {'cluster': 'dev', 'namespace': 'pipeline', 'pod': pod,
                       'controller': 'wf', 'controllerKind': 'workflow', 'node': 'n1'},
        'labels': labels if labels is not None else {'user': 'alice', 'pod-type': 'task', 'project': 'team-a'},
        'minutes': 120,
        'cpuCoreHours': 4.0, 'cpuCost': 0.3,
        'ramByteHours': 8 * opencost.GIB, 'ramCost': 0.28,
        'gpuHours': 2.0, 'gpuCost': 32.0,
        'pvCost': 0, 'networkCost': 0, 'sharedCost': 0, 'externalCost': 0,
        'totalCost': 32.58,
    }
    allocation.update(kw)
    return allocation


def _resp(payload, status=200):
    resp = mock.Mock(status_code=status, text='boom')
    resp.json.return_value = payload
    return resp


class OpenCostClientTest(unittest.TestCase):

    def test_allocation_rows_parses_and_normalizes(self):
        payload = {'code': 200, 'status': 'success', 'data': [{'dev/pipeline/p1': _alloc()}]}
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.opencost.requests.get', return_value=_resp(payload)) as get:
            rows = opencost.allocation_rows('2026-11-15', aggregate='cluster,namespace,pod')
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['pod'], 'p1')
        self.assertEqual(row['namespace'], 'pipeline')
        self.assertEqual(row['cluster'], 'dev')
        self.assertEqual(row['cpu_core_hours'], 4.0)
        self.assertEqual(row['ram_gb_hours'], 8.0)
        self.assertEqual(row['gpu_hours'], 2.0)
        self.assertEqual(row['gpu_cost'], 32.0)
        self.assertEqual(row['total_cost'], 32.58)
        self.assertEqual(row['labels']['user'], 'alice')
        self.assertEqual(row['window_start'], '2026-11-14T16:00:00Z')
        call = get.call_args
        self.assertEqual(call.args[0], 'http://opencost.opencost.svc:9003/allocation')
        self.assertEqual(call.kwargs['params']['window'], '2026-11-15')
        self.assertEqual(call.kwargs['params']['aggregate'], 'cluster,namespace,pod')
        self.assertEqual(call.kwargs['params']['includeIdle'], 'false')

    def test_token_sent_when_configured(self):
        payload = {'code': 200, 'status': 'success', 'data': [{}]}
        conf_map = dict(BASE_CONF, OPENCOST_API_TOKEN='tok')
        with mock.patch.dict(conf, conf_map), \
             mock.patch('myapp.utils.billing.opencost.requests.get', return_value=_resp(payload)) as get:
            opencost.raw_allocation('today')
        self.assertEqual(get.call_args.kwargs['headers']['Authorization'], 'Bearer tok')

    def test_requires_config(self):
        with mock.patch.dict(conf, {'OPENCOST_API_URL': ''}):
            with self.assertRaises(MyappException):
                opencost.raw_allocation('today')

    def test_unreachable_raises(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.opencost.requests.get',
                        side_effect=requests.ConnectionError('refused')):
            with self.assertRaises(MyappException):
                opencost.raw_allocation('today')

    def test_http_error_raises(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.opencost.requests.get', return_value=_resp({}, status=500)):
            with self.assertRaises(MyappException):
                opencost.raw_allocation('today')

    def test_error_code_raises(self):
        payload = {'code': 500, 'status': 'error', 'data': []}
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.opencost.requests.get', return_value=_resp(payload)):
            with self.assertRaises(MyappException):
                opencost.raw_allocation('today')

    def test_missing_data_raises(self):
        with mock.patch.dict(conf, BASE_CONF), \
             mock.patch('myapp.utils.billing.opencost.requests.get',
                        return_value=_resp({'code': 200, 'status': 'success'})):
            with self.assertRaises(MyappException):
                opencost.raw_allocation('today')

    def test_labels_json_string_parsed(self):
        row = opencost.normalize_allocation('k', _alloc(labels=json.dumps({'user': 'bob'})))
        self.assertEqual(row['labels'], {'user': 'bob'})

    def test_invalid_labels_json_raises(self):
        with self.assertRaises(ValueError):
            opencost.normalize_allocation('k', _alloc(labels='not-json'))


class MeteringAggregateTest(unittest.TestCase):

    def test_row_username_precedence(self):
        self.assertEqual(metering.row_username({'labels': {'run-rtx': 'a', 'user': 'b'}}), 'a')
        self.assertEqual(metering.row_username({'labels': {'pipeline-username': 'c', 'user': 'b'}}), 'c')
        self.assertEqual(metering.row_username({'labels': {}}), '')

    def test_row_project(self):
        self.assertEqual(metering.row_project({'labels': {'project': 'team-a', 'org': 'public'}}), 'team-a')
        self.assertEqual(metering.row_project({'labels': {'org': 'public'}}), 'public')

    def test_day_window_rfc3339(self):
        self.assertEqual(metering.day_window_rfc3339('2026-11-15'),
                         '2026-11-14T16:00:00Z,2026-11-15T16:00:00Z')

    def test_month_window_rfc3339(self):
        now = datetime.datetime(2026, 11, 15, 10, 0, 0, tzinfo=metering.BILL_TZ)
        self.assertEqual(metering.month_window_rfc3339(now=now),
                         '2026-10-31T16:00:00Z,2026-11-15T02:00:00Z')

    def test_pod_rows_adds_attribution(self):
        raw = [{'pod': 'p1', 'labels': {'run-username': 'alice', 'project': 'team-a', 'pod-type': 'task'},
                'cpu_core_hours': 1.0, 'ram_gb_hours': 2.0, 'gpu_hours': 0.0,
                'cpu_cost': 0.1, 'ram_cost': 0.2, 'gpu_cost': 0.0, 'total_cost': 0.3,
                'minutes': 60, 'namespace': 'pipeline', 'controller_kind': 'workflow'}]
        with mock.patch('myapp.utils.billing.opencost.allocation_rows', return_value=raw) as mocked:
            rows = metering.pod_rows('today')
        self.assertEqual(mocked.call_args.kwargs['aggregate'], 'cluster,namespace,pod')
        self.assertEqual(rows[0]['user'], 'alice')
        self.assertEqual(rows[0]['project'], 'team-a')
        self.assertEqual(rows[0]['pod_type'], 'task')

    def test_usage_by_user_and_project(self):
        raw = [
            {'pod': 'p1', 'labels': {'user': 'alice', 'project': 'team-a'}, 'minutes': 60,
             'cpu_core_hours': 2.0, 'ram_gb_hours': 4.0, 'gpu_hours': 1.0,
             'cpu_cost': 0.5, 'ram_cost': 0.5, 'gpu_cost': 16.0, 'total_cost': 17.0, 'controller_kind': 'workflow'},
            {'pod': 'p2', 'labels': {'user': 'alice', 'project': 'team-a'}, 'minutes': 30,
             'cpu_core_hours': 1.0, 'ram_gb_hours': 2.0, 'gpu_hours': 0.0,
             'cpu_cost': 0.25, 'ram_cost': 0.25, 'gpu_cost': 0.0, 'total_cost': 0.5, 'controller_kind': 'job'},
            {'pod': 'p3', 'labels': {'user': 'bob', 'org': 'public'}, 'minutes': 60,
             'cpu_core_hours': 1.0, 'ram_gb_hours': 1.0, 'gpu_hours': 0.0,
             'cpu_cost': 0.1, 'ram_cost': 0.1, 'gpu_cost': 0.0, 'total_cost': 0.2, 'controller_kind': 'job'},
        ]
        with mock.patch('myapp.utils.billing.opencost.allocation_rows', return_value=raw):
            by_user = metering.usage_by_user('2026-11-15')
            by_project = metering.usage_by_project('2026-11-15')
        self.assertEqual(by_user['alice']['pod_count'], 2)
        self.assertEqual(by_user['alice']['total_cost'], 17.5)
        self.assertEqual(by_user['alice']['gpu_hours'], 1.0)
        self.assertEqual(by_user['bob']['total_cost'], 0.2)
        self.assertEqual(by_project['team-a']['pod_count'], 2)
        self.assertEqual(by_project['public']['pod_count'], 1)

    def test_month_usage_filters_by_user_and_project(self):
        raw = [
            {'pod': 'p1', 'labels': {'user': 'alice', 'project': 'team-a'}, 'minutes': 60,
             'cpu_core_hours': 2.0, 'ram_gb_hours': 4.0, 'gpu_hours': 1.0, 'total_cost': 1.0},
            {'pod': 'p2', 'labels': {'user': 'bob', 'project': 'team-b'}, 'minutes': 60,
             'cpu_core_hours': 3.0, 'ram_gb_hours': 6.0, 'gpu_hours': 2.0, 'total_cost': 2.0},
        ]
        with mock.patch('myapp.utils.billing.opencost.allocation_rows', return_value=raw):
            self.assertEqual(metering.month_usage(username='alice'), {'cpu': 2.0, 'memory': 4.0, 'gpu': 1.0})
            self.assertEqual(metering.month_usage(project='team-b'), {'cpu': 3.0, 'memory': 6.0, 'gpu': 2.0})
            self.assertEqual(metering.month_usage(), {'cpu': 5.0, 'memory': 10.0, 'gpu': 3.0})

    def test_month_usage_propagates_opencost_failure(self):
        with mock.patch('myapp.utils.billing.opencost.allocation_rows',
                        side_effect=MyappException('OpenCost 不可达')):
            with self.assertRaises(MyappException):
                metering.month_usage(username='alice')


class ManifestStaticGuardTest(unittest.TestCase):

    def _load(self, *parts):
        path = os.path.join(ROOT, *parts)
        with open(path, encoding='utf-8') as f:
            return [doc for doc in yaml.safe_load_all(f) if doc]

    def _find(self, docs, kind, name=None):
        for doc in docs:
            if doc.get('kind') == kind and (name is None or doc.get('metadata', {}).get('name') == name):
                return doc
        return None

    def test_opencost_manifest(self):
        docs = self._load('install', 'kubernetes', 'opencost', 'opencost.yaml')
        cm = self._find(docs, 'ConfigMap', 'custom-pricing-model')
        self.assertIsNotNone(cm)
        data = cm['data']
        self.assertEqual(data['provider'], 'custom')
        self.assertEqual(float(data['CPU']), 0.075)
        self.assertEqual(float(data['RAM']), 0.035)
        self.assertEqual(float(data['GPU']), 16.0)
        deployment = self._find(docs, 'Deployment', 'opencost')
        container = deployment['spec']['template']['spec']['containers'][0]
        self.assertTrue(container['image'].startswith('ghcr.io/opencost/opencost:'))
        env = {item['name']: item.get('value') for item in container['env']}
        self.assertEqual(env['CONFIG_PATH'], '/tmp/custom-config')
        self.assertEqual(env['API_PORT'], '9003')
        self.assertIn('PROMETHEUS_SERVER_ENDPOINT', env)
        service = self._find(docs, 'Service', 'opencost')
        self.assertEqual(service['spec']['ports'][0]['port'], 9003)
        self.assertIsNotNone(self._find(docs, 'ClusterRole', 'opencost'))

    def test_lago_manifest(self):
        docs = self._load('install', 'kubernetes', 'lago', 'lago.yaml')
        self.assertIsNotNone(self._find(docs, 'Namespace', 'lago'))
        service = self._find(docs, 'Service', 'lago-api')
        self.assertEqual(service['spec']['ports'][0]['port'], 3000)
        self.assertIsNotNone(self._find(docs, 'Deployment', 'lago-api'))
        self.assertIsNotNone(self._find(docs, 'Deployment', 'lago-worker'))
        self.assertIsNotNone(self._find(docs, 'Deployment', 'lago-postgres'))
        self.assertIsNotNone(self._find(docs, 'Deployment', 'lago-redis'))


if __name__ == '__main__':
    unittest.main()
