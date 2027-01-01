"""TensorBoard（L48-11）单测：Deployment/Service/VirtualService 生成 + apply/delete/status（mock k8s）。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_tensorboard.py'
"""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from kubernetes.client.rest import ApiException

from myapp.utils import tensorboard as tb


class _FakeAppsApi:
    def __init__(self):
        self.deployments = {}
        self.calls = []

    def read_namespaced_deployment(self, name, namespace):
        self.calls.append(('read', name, namespace))
        if name not in self.deployments:
            raise ApiException(status=404, reason='Not Found')
        return self.deployments[name]

    def create_namespaced_deployment(self, namespace, body):
        self.calls.append(('create', namespace, body['metadata']['name']))
        self.deployments[body['metadata']['name']] = SimpleNamespace(
            status=SimpleNamespace(ready_replicas=1, replicas=1))
        return body

    def replace_namespaced_deployment(self, name, namespace, body):
        self.calls.append(('replace', name, namespace))
        return body

    def delete_namespaced_deployment(self, name, namespace):
        self.calls.append(('delete', name, namespace))
        if name not in self.deployments:
            raise ApiException(status=404, reason='Not Found')
        del self.deployments[name]
        return {}


class _FakeV1Api:
    def __init__(self):
        self.services = set()
        self.calls = []
        self.api_client = SimpleNamespace()

    def read_namespaced_service(self, name, namespace):
        if name not in self.services:
            raise ApiException(status=404, reason='Not Found')
        return {'metadata': {'name': name}}

    def create_namespaced_service(self, namespace, body):
        self.calls.append(('create', body['metadata']['name']))
        self.services.add(body['metadata']['name'])
        return body

    def replace_namespaced_service(self, name, namespace, body):
        self.calls.append(('replace', name))
        return body

    def delete_namespaced_service(self, name, namespace):
        self.calls.append(('delete', name))
        if name not in self.services:
            raise ApiException(status=404, reason='Not Found')
        self.services.discard(name)
        return {}


class _FakeCustomObjectsApi:
    def __init__(self):
        self.objects = set()
        self.calls = []

    def get_namespaced_custom_object(self, **kwargs):
        key = (kwargs['plural'], kwargs['name'])
        if key not in self.objects:
            raise ApiException(status=404, reason='Not Found')
        return {}

    def create_namespaced_custom_object(self, **kwargs):
        self.calls.append(('create', kwargs['plural'], kwargs['body']['metadata']['name']))
        self.objects.add((kwargs['plural'], kwargs['body']['metadata']['name']))
        return kwargs['body']

    def replace_namespaced_custom_object(self, **kwargs):
        self.calls.append(('replace', kwargs['plural'], kwargs['name']))
        return kwargs['body']

    def delete_namespaced_custom_object(self, **kwargs):
        self.calls.append(('delete', kwargs['plural'], kwargs['name']))
        key = (kwargs['plural'], kwargs['name'])
        if key not in self.objects:
            raise ApiException(status=404, reason='Not Found')
        self.objects.discard(key)
        return {}


class _FakeK8s:
    def __init__(self):
        self.AppsV1Api = _FakeAppsApi()
        self.v1 = _FakeV1Api()
        self.CustomObjectsApi = _FakeCustomObjectsApi()


class TestNamingAndLogdir(unittest.TestCase):
    def test_tensorboard_name(self):
        self.assertEqual(tb.tensorboard_name('notebook', 12), 'tensorboard-notebook-12')
        self.assertTrue(len(tb.tensorboard_name('workflow', 123456789)) <= 52)

    def test_validate_logdir(self):
        self.assertEqual(tb.validate_logdir('/mnt/alice/logs/run1', 'alice'), '/mnt/alice/logs/run1')
        self.assertEqual(tb.validate_logdir('/mnt/alice', 'alice'), '/mnt/alice')
        for bad in ('/etc/passwd', '/mnt/bob/logs', 'relative/path', '/mnt/alice/../bob', ''):
            with self.assertRaises(ValueError, msg=bad):
                tb.validate_logdir(bad, 'alice')
        with self.assertRaises(ValueError):
            tb.validate_logdir('/mnt/alice/logs', '')


class TestManifests(unittest.TestCase):
    def test_build_deployment(self):
        deployment = tb.build_tensorboard_deployment(
            'tensorboard-notebook-1', 'jupyter', '/mnt/alice/logs', 'alice',
            image='custom/tensorboard:1', node_selector='cpu=true;notebook=true',
            image_pull_secrets=['hub-secret'], env={'FOO': 'bar'}, path_prefix='/tb')
        self.assertEqual(deployment['apiVersion'], 'apps/v1')
        self.assertEqual(deployment['kind'], 'Deployment')
        self.assertEqual(deployment['metadata']['namespace'], 'jupyter')
        container = deployment['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['name'], 'tensorboard')
        self.assertEqual(container['image'], 'custom/tensorboard:1')
        self.assertEqual(container['command'], ['tensorboard'])
        self.assertIn('--logdir=/mnt/alice/logs', container['args'])
        self.assertIn('--host=0.0.0.0', container['args'])
        self.assertIn('--port=6006', container['args'])
        self.assertIn('--path_prefix=/tb', container['args'])
        self.assertEqual(container['ports'][0]['containerPort'], 6006)
        mount_paths = [m['mountPath'] for m in container['volumeMounts']]
        self.assertIn('/mnt/alice', mount_paths)
        volumes = deployment['spec']['template']['spec']['volumes']
        self.assertEqual(volumes[0]['persistentVolumeClaim']['claimName'], 'kubeflow-user-workspace')
        self.assertEqual(deployment['spec']['template']['spec']['nodeSelector'],
                         {'cpu': 'true', 'notebook': 'true'})
        self.assertEqual(deployment['spec']['template']['spec']['imagePullSecrets'], [{'name': 'hub-secret'}])
        env = {item['name']: item['value'] for item in container['env']}
        self.assertEqual(env['FOO'], 'bar')

    def test_default_image(self):
        deployment = tb.build_tensorboard_deployment('tensorboard-notebook-2', 'jupyter',
                                                     '/mnt/alice', 'alice')
        container = deployment['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['image'], tb.default_image())
        self.assertTrue(container['image'].startswith('tensorflow/tensorboard'))

    def test_invalid_name_rejected(self):
        with self.assertRaises(ValueError):
            tb.build_tensorboard_deployment('Bad_Name', 'jupyter', '/mnt/alice', 'alice')

    def test_build_service(self):
        service = tb.build_tensorboard_service('tensorboard-notebook-1', 'jupyter')
        self.assertEqual(service['kind'], 'Service')
        self.assertEqual(service['spec']['ports'][0]['port'], 6006)
        self.assertEqual(service['spec']['selector'], {'app': 'tensorboard-notebook-1'})

    def test_build_virtualservice(self):
        vs = tb.build_tensorboard_virtualservice('tensorboard-notebook-1', 'jupyter',
                                                 'tensorboard-notebook-1.local.com',
                                                 path_prefix='/tb')
        self.assertEqual(vs['kind'], 'VirtualService')
        self.assertEqual(vs['spec']['hosts'], ['tensorboard-notebook-1.local.com'])
        rule = vs['spec']['http'][0]
        self.assertEqual(rule['match'], [{'uri': {'prefix': '/tb/'}}])
        self.assertEqual(rule['route'][0]['destination']['host'],
                         'tensorboard-notebook-1.jupyter.svc.cluster.local')
        with self.assertRaises(ValueError):
            tb.build_tensorboard_virtualservice('x', 'jupyter', '')

    def test_host_and_url(self):
        self.assertEqual(tb.tensorboard_host('tb-1', '*.local.com'), 'tb-1.local.com')
        self.assertEqual(tb.tensorboard_url('tb-1.local.com'), 'http://tb-1.local.com')
        self.assertEqual(tb.tensorboard_url('tb-1.local.com', port='30000'), 'http://tb-1.local.com:30000')


class TestApplyDeleteStatus(unittest.TestCase):
    def test_apply_creates_then_replaces(self):
        k8s = _FakeK8s()
        deployment = tb.build_tensorboard_deployment('tensorboard-notebook-1', 'jupyter',
                                                     '/mnt/alice/logs', 'alice')
        service = tb.build_tensorboard_service('tensorboard-notebook-1', 'jupyter')
        vs = tb.build_tensorboard_virtualservice('tensorboard-notebook-1', 'jupyter',
                                                 'tensorboard-notebook-1.local.com')
        tb.apply_tensorboard(k8s, deployment, service, vs)
        self.assertIn(('create', 'jupyter', 'tensorboard-notebook-1'), k8s.AppsV1Api.calls)
        self.assertIn(('create', 'tensorboard-notebook-1'), k8s.v1.calls)
        self.assertIn(('create', 'virtualservices', 'tensorboard-notebook-1'), k8s.CustomObjectsApi.calls)
        # 已存在 → replace 路径
        k8s.AppsV1Api.calls.clear()
        k8s.v1.calls.clear()
        k8s.CustomObjectsApi.calls.clear()
        tb.apply_tensorboard(k8s, deployment, service, vs)
        self.assertIn(('replace', 'tensorboard-notebook-1', 'jupyter'), k8s.AppsV1Api.calls)
        self.assertIn(('replace', 'tensorboard-notebook-1'), k8s.v1.calls)
        self.assertIn(('replace', 'virtualservices', 'tensorboard-notebook-1'), k8s.CustomObjectsApi.calls)

    def test_apply_other_error_raises(self):
        class BrokenApps(_FakeAppsApi):
            def read_namespaced_deployment(self, name, namespace):
                raise ApiException(status=500, reason='boom')

        k8s = _FakeK8s()
        k8s.AppsV1Api = BrokenApps()
        deployment = tb.build_tensorboard_deployment('tensorboard-notebook-1', 'jupyter',
                                                     '/mnt/alice/logs', 'alice')
        service = tb.build_tensorboard_service('tensorboard-notebook-1', 'jupyter')
        with self.assertRaises(ApiException):
            tb.apply_tensorboard(k8s, deployment, service)

    def test_delete_idempotent(self):
        k8s = _FakeK8s()
        result = tb.delete_tensorboard(k8s, 'tensorboard-notebook-1', 'jupyter')
        self.assertEqual(result['deleted'], [])

        class BrokenCustom(_FakeCustomObjectsApi):
            def delete_namespaced_custom_object(self, **kwargs):
                raise ApiException(status=500, reason='boom')

        k8s2 = _FakeK8s()
        k8s2.CustomObjectsApi = BrokenCustom()
        with self.assertRaises(ApiException):
            tb.delete_tensorboard(k8s2, 'tensorboard-notebook-1', 'jupyter')

    def test_query_status(self):
        k8s = _FakeK8s()
        status = tb.query_tensorboard_status(k8s, 'tensorboard-notebook-1', 'jupyter')
        self.assertFalse(status['exists'])
        self.assertFalse(status['ready'])
        k8s.AppsV1Api.deployments['tensorboard-notebook-1'] = SimpleNamespace(
            status=SimpleNamespace(ready_replicas=1, replicas=1))
        status = tb.query_tensorboard_status(k8s, 'tensorboard-notebook-1', 'jupyter')
        self.assertTrue(status['exists'])
        self.assertTrue(status['ready'])
        self.assertEqual(status['ready_replicas'], 1)


if __name__ == '__main__':
    unittest.main()
