"""算力市场（WP-B2）：各集群节点空闲 GPU/CPU/内存与 RENTAL_PRICES 单价；节点数据来自 k8s。"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, conf
from myapp.exceptions import MyappException
from myapp.utils.rental import market

BASE_CONF = {
    'RENTAL_PRICES': {'V100': 16.0, 't4': 9.0},
    'CLUSTERS': {
        'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/dev-kubeconfig', 'HOST': 'rental.example.com'},
    },
    'ENVIRONMENT': 'dev',
}


def _node(name, cpu='8', memory='32Gi', gpu='2', gpu_type='V100', ready=True, taints=None):
    labels = {}
    if gpu_type:
        labels['gpu-type'] = gpu_type
    conditions = [SimpleNamespace(type='Ready', status='True' if ready else 'False')]
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, labels=labels),
        status=SimpleNamespace(
            allocatable={'cpu': cpu, 'memory': memory, 'nvidia.com/gpu': gpu},
            conditions=conditions),
        spec=SimpleNamespace(taints=taints or []),
    )


def _pod(node_name, cpu='2', memory='4Gi', gpu='1', phase='Running'):
    requests = {'cpu': cpu, 'memory': memory, 'nvidia.com/gpu': gpu}
    container = SimpleNamespace(resources=SimpleNamespace(requests=requests))
    return SimpleNamespace(
        status=SimpleNamespace(phase=phase),
        spec=SimpleNamespace(node_name=node_name, containers=[container]),
    )


def _mk_k8s(nodes, pods):
    k8s = mock.Mock()
    k8s.v1.list_node.return_value = SimpleNamespace(items=nodes)
    k8s.v1.list_pod_for_all_namespaces.return_value = SimpleNamespace(items=pods)
    return k8s


class RentalMarketTest(unittest.TestCase):

    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        patcher = mock.patch.dict(conf, BASE_CONF)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_price_lookup_case_insensitive(self):
        self.assertEqual(market.price_for_gpu_type('v100'), 16.0)
        self.assertEqual(market.price_for_gpu_type('T4'), 9.0)
        self.assertIsNone(market.price_for_gpu_type('H100'))

    def test_rental_prices_missing_raises(self):
        with mock.patch.dict(conf, {'RENTAL_PRICES': None}):
            with self.assertRaises(MyappException):
                market.rental_prices()

    def test_cluster_market_free_resources(self):
        nodes = [_node('node-1'), _node('node-2', gpu_type='T4')]
        pods = [
            _pod('node-1', cpu='2', memory='4Gi', gpu='1'),
            _pod('node-2', cpu='500m', memory='1Gi', gpu='0'),
            _pod('node-2', cpu='4', memory='8Gi', gpu='2', phase='Succeeded'),  # 终态 Pod 不占资源
        ]
        k8s = _mk_k8s(nodes, pods)
        rows = market.cluster_market('dev', k8s_client=k8s)
        by_node = {row['node']: row for row in rows}
        n1 = by_node['node-1']
        self.assertEqual(n1['cpu_total'], 8)
        self.assertEqual(n1['cpu_used'], 2)
        self.assertEqual(n1['cpu_free'], 6)
        self.assertEqual(n1['memory_total'], 32)
        self.assertEqual(n1['memory_free'], 28)
        self.assertEqual(n1['gpu_total'], 2)
        self.assertEqual(n1['gpu_used'], 1)
        self.assertEqual(n1['gpu_free'], 1)
        self.assertEqual(n1['gpu_type'], 'V100')
        self.assertEqual(n1['price_per_gpu_hour'], 16.0)
        self.assertEqual(n1['whole_machine_price_per_hour'], 32.0)
        n2 = by_node['node-2']
        self.assertEqual(n2['cpu_free'], 7.5)
        self.assertEqual(n2['gpu_free'], 2)
        self.assertEqual(n2['price_per_gpu_hour'], 9.0)

    def test_blocked_nodes_free_zero(self):
        nodes = [
            _node('not-ready', ready=False),
            _node('tainted', taints=[SimpleNamespace(key='dedicated', value='x', effect='NoSchedule')]),
        ]
        k8s = _mk_k8s(nodes, [])
        rows = {row['node']: row for row in market.cluster_market('dev', k8s_client=k8s)}
        self.assertEqual(rows['not-ready']['status'], 'NotReady')
        self.assertEqual(rows['not-ready']['gpu_free'], 0)
        self.assertEqual(rows['not-ready']['cpu_free'], 0)
        self.assertEqual(rows['tainted']['gpu_free'], 0)
        self.assertFalse(rows['tainted']['schedulable'])

    def test_market_overview_reads_clusters(self):
        k8s = _mk_k8s([_node('node-1')], [])
        with mock.patch.object(market, 'cluster_k8s', return_value=k8s) as factory:
            result = market.market_overview()
        factory.assert_called_once_with('dev')
        self.assertEqual(result['prices'], BASE_CONF['RENTAL_PRICES'])
        self.assertEqual(result['clusters'][0]['name'], 'dev')
        self.assertEqual(result['clusters'][0]['nodes'][0]['node'], 'node-1')

    def test_k8s_unreachable_raises(self):
        with mock.patch('myapp.utils.rental.K8s', side_effect=RuntimeError('apiserver down')):
            with self.assertRaises(RuntimeError):
                market.market_overview()

    def test_unknown_cluster_rejected(self):
        with self.assertRaises(MyappException):
            market.cluster_market('nope', k8s_client=_mk_k8s([], []))


if __name__ == '__main__':
    unittest.main()
