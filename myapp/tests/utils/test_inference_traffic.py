"""推理服务增强（L63-2 非网关项）纯函数单测：分流/header 路由/复制/优先级/HPA/滚动/禁用LB/泛域名/配置挂载。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_inference_traffic.py'
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from types import SimpleNamespace

from kubernetes.client.rest import ApiException

from myapp.utils import inference_traffic as traffic


class _FakeCustomObjectsApi:
    def __init__(self, existing=False):
        self.existing = existing
        self.calls = []

    def get_namespaced_custom_object(self, **kwargs):
        self.calls.append(('get', kwargs))
        if not self.existing:
            raise ApiException(status=404, reason='Not Found')
        return {}

    def create_namespaced_custom_object(self, **kwargs):
        self.calls.append(('create', kwargs))
        return kwargs['body']

    def replace_namespaced_custom_object(self, **kwargs):
        self.calls.append(('replace', kwargs))
        return kwargs['body']


def _service(**overrides):
    project = SimpleNamespace(service_namespace='service', cluster={'SERVICE_DOMAIN': 'local.com', 'NAME': 'dev'})
    data = {
        'id': 7,
        'name': 'svc-a',
        'namespace': 'service',
        'project': project,
        'host': '',
        'ports': '8000,8001',
        'canary': '',
        'shadow': '',
        'hpa': '',
        'cronhpa': '',
        'min_replicas': 1,
        'max_replicas': 1,
        'resource_gpu': '0',
        'priority': 1,
        'env': '',
        'inference_config': '',
        'volume_mount': '',
        'expand': '{}',
    }
    data.update(overrides)
    return SimpleNamespace(**data)


class TestTrafficSpec(unittest.TestCase):
    def test_parse_valid(self):
        parsed = traffic.parse_traffic_spec('svc-b:20%,svc-c:30%')
        self.assertEqual(parsed, [{'service': 'svc-b', 'weight': 20}, {'service': 'svc-c', 'weight': 30}])
        self.assertEqual(traffic.parse_traffic_spec(''), [])
        self.assertEqual(traffic.parse_traffic_spec(None), [])

    def test_parse_errors(self):
        for bad in ('svc-b', 'svc-b:20', 'svc-b:abc%', 'svc-b:101%',
                    'svc-b:60%,svc-c:50%', 'svc-b:10%,svc-b:20%', 'Bad_Name:10%'):
            with self.assertRaises(ValueError, msg=bad):
                traffic.parse_traffic_spec(bad)

    def test_weighted_route_list(self):
        routes = traffic.weighted_route_list('svc-a', 'service', 8000, 'svc-b:20%')
        self.assertEqual(len(routes), 2)
        self.assertEqual(routes[0]['weight'], 20)
        self.assertEqual(routes[0]['destination']['host'], 'svc-b.service.svc.cluster.local')
        self.assertEqual(routes[1]['weight'], 80)
        self.assertEqual(routes[1]['destination']['host'], 'svc-a.service.svc.cluster.local')

    def test_weighted_route_full_cover_no_self(self):
        routes = traffic.weighted_route_list('svc-a', 'service', 8000, 'svc-b:100%')
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]['destination']['host'], 'svc-b.service.svc.cluster.local')

    def test_weighted_route_no_canary(self):
        routes = traffic.weighted_route_list('svc-a', 'service', 8000, '')
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]['destination']['host'], 'svc-a.service.svc.cluster.local')
        self.assertNotIn('weight', routes[0])

    def test_mirror_first_entry(self):
        mirror, percent = traffic.mirror_config('svc-shadow:20%,svc-other:30%', 'service', 8000)
        self.assertEqual(mirror, {'host': 'svc-shadow.service.svc.cluster.local', 'port': {'number': 8000}})
        self.assertEqual(percent, 20)
        self.assertEqual(traffic.mirror_config('', 'service', 8000), (None, None))


class TestHeaderRoutesAndVirtualService(unittest.TestCase):
    def test_parse_header_routes_valid(self):
        raw = [{'header': 'x-canary', 'value': 'v2', 'service': 'svc-v2'}]
        self.assertEqual(traffic.parse_header_routes(raw), raw)
        service = _service(expand=json.dumps({'header_routes': raw}))
        self.assertEqual(traffic.parse_header_routes(service), raw)
        self.assertEqual(traffic.parse_header_routes(json.dumps(raw)), raw)

    def test_parse_header_routes_invalid(self):
        for bad in (
            [{'header': 'x-canary', 'service': 'svc-v2'}],
            [{'value': 'v2', 'service': 'svc-v2'}],
            [{'header': 'x-canary', 'value': 'v2'}],
            [{'header': 'bad header', 'value': 'v2', 'service': 'svc-v2'}],
            [{'header': 'x-canary', 'value': 'v2', 'service': 'Bad_Svc'}],
            {'header': 'x'},
            'not-json',
        ):
            with self.assertRaises(ValueError, msg=repr(bad)):
                traffic.parse_header_routes(bad)
        with self.assertRaises(ValueError):
            traffic.parse_header_routes(_service(expand='not-json'))

    def test_build_virtual_service(self):
        vs = traffic.build_virtual_service(
            'svc-a', 'service', 'svc-a.local.com', 8000,
            canary='svc-b:20%', shadow='svc-shadow:10%',
            header_routes=[{'header': 'x-canary', 'value': 'v2', 'service': 'svc-v2'}],
            gateways=['kubeflow/kubeflow-gateway'])
        self.assertEqual(vs['apiVersion'], 'networking.istio.io/v1alpha3')
        self.assertEqual(vs['kind'], 'VirtualService')
        self.assertEqual(vs['metadata'], {'name': 'svc-a', 'namespace': 'service'})
        self.assertEqual(vs['spec']['hosts'], ['svc-a.local.com'])
        http = vs['spec']['http']
        self.assertEqual(len(http), 2)
        header_rule = http[0]
        self.assertEqual(header_rule['match'], [{'headers': {'x-canary': {'exact': 'v2'}}}])
        self.assertEqual(header_rule['route'][0]['destination']['host'], 'svc-v2.service.svc.cluster.local')
        default_rule = http[1]
        self.assertEqual([r['weight'] for r in default_rule['route']], [20, 80])
        self.assertEqual(default_rule['mirror']['host'], 'svc-shadow.service.svc.cluster.local')
        self.assertEqual(default_rule['mirrorPercentage'], {'value': 10})

    def test_build_virtual_service_requires_host(self):
        with self.assertRaises(ValueError):
            traffic.build_virtual_service('svc-a', 'service', '', 8000)

    def test_apply_virtual_service_create_or_replace(self):
        body = traffic.build_virtual_service('svc-a', 'service', 'svc-a.local.com', 8000)
        api = _FakeCustomObjectsApi(existing=False)
        k8s = SimpleNamespace(CustomObjectsApi=api)
        traffic.apply_virtual_service(k8s, body)
        self.assertEqual([c[0] for c in api.calls], ['get', 'create'])
        api2 = _FakeCustomObjectsApi(existing=True)
        traffic.apply_virtual_service(SimpleNamespace(CustomObjectsApi=api2), body)
        self.assertEqual([c[0] for c in api2.calls], ['get', 'replace'])


class TestPriority(unittest.TestCase):
    def test_priority_class_high_low(self):
        high = traffic.priority_class(1)
        low = traffic.priority_class(0)
        self.assertEqual(high['apiVersion'], 'scheduling.k8s.io/v1')
        self.assertEqual(high['kind'], 'PriorityClass')
        self.assertEqual(high['metadata']['name'], 'inference-high')
        self.assertEqual(low['metadata']['name'], 'inference-low')
        self.assertGreater(high['value'], low['value'])
        self.assertEqual(traffic.priority_class_name(1), 'inference-high')
        self.assertEqual(traffic.deployment_priority_patch(0),
                         {'spec': {'template': {'spec': {'priorityClassName': 'inference-low'}}}})

    def test_priority_invalid(self):
        with self.assertRaises(ValueError):
            traffic.priority_class('high')

    def test_sort_services_by_priority(self):
        services = [_service(name='a', priority=0), _service(name='b', priority=1)]
        self.assertEqual([s.name for s in traffic.sort_services_by_priority(services)], ['b', 'a'])


class TestHpa(unittest.TestCase):
    def test_parse_cpu_mem(self):
        metrics = traffic.parse_hpa_metrics('cpu:50%,mem:70%')
        self.assertEqual(metrics[0]['type'], 'Resource')
        self.assertEqual(metrics[0]['resource']['name'], 'cpu')
        self.assertEqual(metrics[0]['resource']['target'], {'type': 'Utilization', 'averageUtilization': 50})
        self.assertEqual(metrics[1]['resource']['name'], 'memory')
        self.assertEqual(metrics[1]['resource']['target']['averageUtilization'], 70)

    def test_parse_gpu_gated_by_gpu_num(self):
        self.assertEqual(traffic.parse_hpa_metrics('gpu:50%', gpu_num=0), [])
        metrics = traffic.parse_hpa_metrics('gpu:50%', gpu_num=2)
        self.assertEqual(len(metrics), 1)
        pod = metrics[0]['pods']
        self.assertEqual(metrics[0]['type'], 'Pods')
        self.assertEqual(pod['metric']['name'], 'container_gpu_usage')
        self.assertEqual(pod['target'], {'type': 'AverageValue', 'averageValue': '0.5'})

    def test_parse_qps_and_custom(self):
        metrics = traffic.parse_hpa_metrics('qps:100,custom:my_metric:12.5')
        self.assertEqual(metrics[0]['pods']['metric']['name'], 'istio_requests_per_second')
        self.assertEqual(metrics[0]['pods']['target']['averageValue'], '100')
        self.assertEqual(metrics[1]['pods']['metric']['name'], 'my_metric')
        self.assertEqual(metrics[1]['pods']['target']['averageValue'], '12.5')

    def test_parse_errors(self):
        for bad in ('cpu:50', 'mem:0%', 'cpu:150%', 'gpu:abc%', 'bad:5'):
            with self.assertRaises(ValueError, msg=bad):
                traffic.parse_hpa_metrics(bad)

    def test_build_hpa(self):
        body = traffic.build_hpa('svc-a', 'service', 1, 5, 'cpu:50%')
        self.assertEqual(body['apiVersion'], 'autoscaling/v2')
        self.assertEqual(body['kind'], 'HorizontalPodAutoscaler')
        self.assertEqual(body['spec']['scaleTargetRef'], {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': 'svc-a'})
        self.assertEqual(body['spec']['minReplicas'], 1)
        self.assertEqual(body['spec']['maxReplicas'], 5)
        self.assertEqual(len(body['spec']['metrics']), 1)
        with self.assertRaises(ValueError):
            traffic.build_hpa('svc-a', 'service', 3, 2, 'cpu:50%')

    def test_build_hpa_for_service_cronhpa_mutex(self):
        service = _service(hpa='cpu:50%', cronhpa='[{"start":"08:00","end":"20:00","replicas":3}]',
                           min_replicas=1, max_replicas=3)
        with self.assertRaises(ValueError):
            traffic.build_hpa_for_service(service)

    def test_build_hpa_for_service_none_when_disabled(self):
        self.assertIsNone(traffic.build_hpa_for_service(_service(hpa='', min_replicas=1, max_replicas=3)))
        self.assertIsNone(traffic.build_hpa_for_service(_service(hpa='cpu:50%', min_replicas=2, max_replicas=2)))

    def test_build_hpa_for_service_uses_resource_gpu(self):
        service = _service(hpa='gpu:50%', min_replicas=1, max_replicas=4, resource_gpu='2')
        body = traffic.build_hpa_for_service(service)
        self.assertEqual(body['spec']['metrics'][0]['pods']['metric']['name'], 'container_gpu_usage')
        service0 = _service(hpa='cpu:50%,gpu:50%', min_replicas=1, max_replicas=4, resource_gpu='0')
        body0 = traffic.build_hpa_for_service(service0)
        self.assertEqual(len(body0['spec']['metrics']), 1)


class TestRollingAndService(unittest.TestCase):
    def test_deployment_strategy(self):
        self.assertIsNone(traffic.deployment_strategy(_service(expand='{}')))
        strategy = traffic.deployment_strategy(_service(expand=json.dumps({'single_pod_rollout': True})))
        self.assertEqual(strategy, {'type': 'RollingUpdate', 'rollingUpdate': {'maxSurge': 0, 'maxUnavailable': 1}})
        with self.assertRaises(ValueError):
            traffic.deployment_strategy(_service(expand='not-json'))

    def test_apply_deployment_strategy(self):
        calls = []

        class FakeApps:
            def patch_namespaced_deployment(self, **kwargs):
                calls.append(kwargs)

        k8s = SimpleNamespace(AppsV1Api=FakeApps())
        traffic.apply_deployment_strategy(k8s, 'service', 'svc-a')
        self.assertEqual(calls[0]['name'], 'svc-a')
        self.assertEqual(calls[0]['body']['spec']['strategy']['rollingUpdate'], {'maxSurge': 0, 'maxUnavailable': 1})

    def test_disable_load_balancer(self):
        self.assertTrue(traffic.load_balancer_disabled(env='FOO=1\ndisable_load_balancer=true'))
        self.assertTrue(traffic.load_balancer_disabled(expand={'disable_load_balancer': True}))
        self.assertFalse(traffic.load_balancer_disabled(env='FOO=1', expand={}))
        self.assertTrue(traffic.load_balancer_disabled(_service(env='disable_load_balancer = true')))

    def test_service_manifest_headless(self):
        manifest = traffic.build_service_manifest('svc-a', 'service', {'app': 'svc-a'}, '8000,8001',
                                                  disable_load_balancer=True)
        self.assertEqual(manifest['spec']['clusterIP'], 'None')
        self.assertEqual(manifest['spec']['ports'][0]['port'], 8000)
        self.assertEqual(manifest['spec']['ports'][1]['port'], 8001)
        normal = traffic.build_service_manifest('svc-a', 'service', {'app': 'svc-a'}, '8000')
        self.assertNotIn('clusterIP', normal['spec'])
        with self.assertRaises(ValueError):
            traffic.build_service_manifest('svc-a', 'service', {}, '8000', service_type='NodePort',
                                           disable_load_balancer=True)


class TestHostValidation(unittest.TestCase):
    def test_normalize_and_validate(self):
        self.assertEqual(traffic.normalize_host('http://Svc-A.Local.COM:8080/path?x=1'), 'svc-a.local.com')
        self.assertEqual(traffic.validate_host('svc-a.local.com', 'local.com'), 'svc-a.local.com')
        self.assertEqual(traffic.validate_host('10.0.0.1', 'local.com'), '10.0.0.1')
        self.assertEqual(traffic.validate_host('', 'local.com'), '')

    def test_invalid_host(self):
        for bad in ('bad_host.local.com', '-bad.local.com', 'a..b', 'bad!host'):
            with self.assertRaises(ValueError, msg=bad):
                traffic.validate_host(bad)

    def test_strict_suffix(self):
        self.assertEqual(traffic.validate_host('svc-a.local.com', '*.local.com', strict_suffix=True),
                         'svc-a.local.com')
        with self.assertRaises(ValueError):
            traffic.validate_host('svc-a.other.com', 'local.com', strict_suffix=True)
        self.assertTrue(traffic.host_matches_wildcard('svc-a.local.com', '*.local.com'))
        self.assertFalse(traffic.host_matches_wildcard('svc-a.other.com', 'local.com'))
        self.assertFalse(traffic.host_matches_wildcard('10.0.0.1', 'local.com'))


class TestConfigMap(unittest.TestCase):
    def test_parse_config_blocks(self):
        text = '---models.config\nmodel_config_list {}\n---monitoring.config\nprometheus {}\n'
        data = traffic.parse_config_blocks(text)
        self.assertEqual(set(data.keys()), {'models.config', 'monitoring.config'})
        self.assertEqual(data['models.config'], 'model_config_list {}')
        self.assertEqual(traffic.parse_config_blocks(''), {})

    def test_parse_config_blocks_invalid(self):
        with self.assertRaises(ValueError):
            traffic.parse_config_blocks('---../etc/passwd\ncontent')
        with self.assertRaises(ValueError):
            traffic.parse_config_blocks('---\ncontent')

    def test_configmap_and_volume_mount(self):
        body = traffic.build_configmap('svc-a', 'service', {'a.conf': 'x=1'}, labels={'app': 'svc-a'})
        self.assertEqual(body['apiVersion'], 'v1')
        self.assertEqual(body['kind'], 'ConfigMap')
        self.assertEqual(body['data'], {'a.conf': 'x=1'})
        self.assertEqual(traffic.config_volume_mount_mount('', 'svc-a'), 'svc-a(configmap):/config/')
        self.assertEqual(traffic.config_volume_mount_mount('pvc(pvc):/mnt', 'svc-a'),
                         'pvc(pvc):/mnt,svc-a(configmap):/config/')
        with self.assertRaises(ValueError):
            traffic.build_configmap('svc-a', 'service', {})


class TestTrafficPlan(unittest.TestCase):
    def test_build_plan_full(self):
        service = _service(
            canary='svc-b:20%', shadow='svc-shadow:5%', hpa='cpu:50%',
            min_replicas=1, max_replicas=4, resource_gpu='1', priority=1,
            inference_config='---config.json\n[{}]',
            volume_mount='pvc(pvc):/mnt',
            expand=json.dumps({
                'single_pod_rollout': True,
                'header_routes': [{'header': 'x-canary', 'value': 'v2', 'service': 'svc-v2'}],
            }),
        )
        plan = traffic.build_traffic_plan(service)
        self.assertEqual(plan['service']['namespace'], 'service')
        self.assertEqual(plan['service']['port'], 8000)
        self.assertEqual(plan['service']['host'], 'svc-a.local.com')
        self.assertTrue(plan['service']['host_matches_wildcard'])
        self.assertEqual(plan['virtual_service']['spec']['http'][0]['match'][0]['headers'],
                         {'x-canary': {'exact': 'v2'}})
        self.assertEqual(plan['hpa']['spec']['maxReplicas'], 4)
        self.assertEqual(plan['priority_class']['metadata']['name'], 'inference-high')
        self.assertEqual(plan['deployment_strategy']['rollingUpdate'], {'maxSurge': 0, 'maxUnavailable': 1})
        self.assertFalse(plan['disable_load_balancer'])
        self.assertEqual(plan['configmap']['data'], {'config.json': '[{}]'})
        self.assertEqual(plan['config_volume_mount'], 'pvc(pvc):/mnt,svc-a(configmap):/config/')

    def test_build_plan_ip_host_no_vs(self):
        service = _service(host='10.1.2.3', ports='8000')
        plan = traffic.build_traffic_plan(service)
        self.assertEqual(plan['service']['host'], '10.1.2.3')
        self.assertIsNone(plan['virtual_service'])
        self.assertFalse(plan['service']['host_matches_wildcard'])

    def test_build_plan_cronhpa_raises(self):
        service = _service(hpa='cpu:50%', cronhpa='[{"start":"08:00","end":"20:00","replicas":3}]',
                           min_replicas=1, max_replicas=3)
        with self.assertRaises(ValueError):
            traffic.build_traffic_plan(service)


if __name__ == '__main__':
    unittest.main()
