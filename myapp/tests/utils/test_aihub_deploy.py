"""AIHub 应用部署（K8s Deployment + Service + Istio VirtualService）。

选型说明：复用平台既有 k8s 部署链路（view_inferenceserving 同款），不引入 KServe/BentoML/MLflow Serving——
AIHub 应用是自带推理函数/Web 界面/异步队列的任意 Python 服务，平台已有多集群 k8s 调度、镜像凭据、
资源组与 Istio 网关链路；KServe 需 Knative/CRD 与自家 ServingRuntime 镜像，BentoML 需 Bento 打包产线，
MLflow Serving 只服务 MLflow 模型 flavor，均不适配「应用自带 app.py」的形态。
"""
import json
import os
import sys
import unittest
from unittest import mock

# 导入 myapp 前构造 MYSQL_SERVICE（与 utils 域其它测试同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf


class _FakeK8s:
    def __init__(self, kubeconfig=''):
        self.kubeconfig = kubeconfig
        self.calls = []

    def create_deployment(self, **kwargs):
        self.calls.append(('create_deployment', kwargs))

    def create_service(self, **kwargs):
        self.calls.append(('create_service', kwargs))

    def create_istio_ingress(self, **kwargs):
        self.calls.append(('create_istio_ingress', kwargs))

    def create_crd(self, **kwargs):
        self.calls.append(('create_crd', kwargs))

    def delete_deployment(self, namespace, name=None, labels=None):
        self.calls.append(('delete_deployment', {'namespace': namespace, 'name': name}))

    def delete_service(self, namespace, name=None, labels=None):
        self.calls.append(('delete_service', {'namespace': namespace, 'name': name}))

    def delete_istio_ingress(self, namespace, name):
        self.calls.append(('delete_istio_ingress', {'namespace': namespace, 'name': name}))

    def delete_crd(self, group, version, plural, namespace, name='', labels=None):
        self.calls.append(('delete_crd', {'namespace': namespace, 'name': name}))


class _FakeUser:
    def __init__(self, username='alice'):
        self.username = username


def _fake_aihub(**kwargs):
    defaults = {
        'id': 1, 'name': 'app1', 'label': 'app1图像分类', 'images': 'ccr.ccs.tencentyun.com/cube-studio/aihub:app1',
        'inference': json.dumps({'resource_gpu': '0', 'resource_cpu': '2', 'resource_memory': '4G'}),
        'pre_train_model': '{}', 'expand': '{}', 'version': 'v20270101',
    }
    defaults.update(kwargs)
    return type('Aihub', (), defaults)()


class DeployTest(unittest.TestCase):

    def setUp(self):
        from myapp.utils import aihub_deploy
        self.mod = aihub_deploy
        self.fake = _FakeK8s()
        self.patches = [
            mock.patch.dict(conf, {
                'AIHUB_NAMESPACE': 'aihub',
                'AIHUB_REDIS_URL': 'redis://redis.kubeflow:6379/0',
                'ENVIRONMENT': 'dev',
                'CLUSTERS': {'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/none', 'SERVICE_DOMAIN': 'service.local.com'}},
            }),
            mock.patch.object(self.mod, 'k8s_client_for', return_value=self.fake),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def _deployment_kwargs(self):
        return next(c[1] for c in self.fake.calls if c[0] == 'create_deployment')

    def test_deploy_creates_deployment_service_and_routes(self):
        result = self.mod.deploy_aihub(_fake_aihub(), _FakeUser())
        self.assertEqual(result['namespace'], 'aihub')
        self.assertEqual(result['host'], 'app1.service.local.com')
        names = [c[0] for c in self.fake.calls]
        self.assertEqual(names.count('create_deployment'), 1)
        self.assertEqual(names.count('create_service'), 1)
        self.assertIn('create_istio_ingress', names)
        self.assertIn('create_crd', names)

        dep = self._deployment_kwargs()
        self.assertEqual(dep['namespace'], 'aihub')
        self.assertEqual(dep['name'], 'app1')
        self.assertEqual(dep['image'], 'ccr.ccs.tencentyun.com/cube-studio/aihub:app1')
        self.assertEqual(dep['labels']['app'], 'app1')
        self.assertEqual(dep['labels']['pod-type'], 'aihub')
        self.assertEqual(dep['replicas'], 1)
        self.assertEqual(dep['ports'], [80])
        self.assertEqual(dep['resource_cpu'], '2')
        self.assertEqual(dep['resource_memory'], '4G')
        self.assertIn('APPNAME=app1', dep['env'])
        self.assertIn('REDIS_URL=redis://redis.kubeflow:6379/0', dep['env'])
        self.assertEqual(dep['command'], ['bash', '-c', 'python app.py web'])

        svc = next(c[1] for c in self.fake.calls if c[0] == 'create_service')
        self.assertEqual(svc['namespace'], 'aihub')
        self.assertEqual(svc['name'], 'app1')
        self.assertEqual(svc['ports'], [80])
        self.assertTrue(svc['disable_load_balancer'])

        vs = next(c[1] for c in self.fake.calls if c[0] == 'create_crd')
        body = vs['body']
        self.assertEqual(body['metadata']['name'], 'app1-path')
        self.assertEqual(body['metadata']['namespace'], 'aihub')
        prefixes = [http['match'][0]['uri']['prefix'] for http in body['spec']['http']]
        self.assertEqual(prefixes, ['/aihub/app1', '/gradio/aihub/app1/'])
        self.assertEqual(vs['plural'], 'virtualservices')
        self.assertEqual(vs['group'], 'networking.istio.io')

    def test_deploy_rejects_placeholder_image(self):
        for images in ('', 'xx', None):
            with self.assertRaises(ValueError) as ctx:
                self.mod.deploy_aihub(_fake_aihub(images=images), _FakeUser())
            self.assertIn('镜像', str(ctx.exception))
        self.assertEqual(self.fake.calls, [])

    def test_deploy_rejects_invalid_app_name(self):
        for name in ('App1', 'app_1', 'a' * 60, '-app', ''):
            with self.assertRaises(ValueError):
                self.mod.deploy_aihub(_fake_aihub(name=name), _FakeUser())

    def test_deploy_reads_env_and_model_path(self):
        aihub = _fake_aihub(pre_train_model=json.dumps('/mnt/alice/models/weights.bin'),
                            inference=json.dumps({'resource_gpu': '1', 'env': 'FOO=bar\nBAZ=1'}))
        self.mod.deploy_aihub(aihub, _FakeUser())
        dep = self._deployment_kwargs()
        self.assertIn('MODEL_PATH=/mnt/alice/models/weights.bin', dep['env'])
        self.assertIn('FOO=bar', dep['env'])
        self.assertIn('RESOURCE_GPU=1', dep['env'])
        self.assertEqual(dep['resource_gpu'], '1')

    def test_uninstall_deletes_resources(self):
        self.mod.uninstall_aihub(_fake_aihub())
        called = {(c[0], c[1]['name']) for c in self.fake.calls}
        self.assertIn(('delete_deployment', 'app1'), called)
        self.assertIn(('delete_service', 'app1'), called)
        self.assertIn(('delete_istio_ingress', 'app1'), called)
        self.assertIn(('delete_crd', 'app1-path'), called)

    def test_missing_cluster_config_raises(self):
        with mock.patch.dict(conf, {'ENVIRONMENT': 'no-such-env'}):
            with self.assertRaises(RuntimeError):
                self.mod.default_cluster()

    def test_k8s_failure_propagates(self):
        with mock.patch.object(self.fake, 'create_deployment', side_effect=ConnectionError('k8s 不可达')):
            with self.assertRaises(ConnectionError):
                self.mod.deploy_aihub(_fake_aihub(), _FakeUser())


if __name__ == '__main__':
    unittest.main()
