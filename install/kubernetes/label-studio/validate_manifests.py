# Label Studio 部署清单静态校验（PyYAML 解析 + 关键字段断言）。
# 无集群环境下的契约验证：image/command/env/卷/PVC/Service 对齐 Istio 代理（labelstudio.kubeflow:8080）。
import os
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, 'labelstudio.yaml')


def _load():
    with open(MANIFEST) as f:
        return list(yaml.safe_load_all(f))


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.docs = _load()

    def test_four_documents(self):
        self.assertEqual(len(self.docs), 4)

    def test_deployment_image_and_command(self):
        dep = [d for d in self.docs if d.get('kind') == 'Deployment'][0]
        container = dep['spec']['template']['spec']['containers'][0]
        # 镜像短名占位（部署时经 IMAGE_REGISTRY 替换，清单不硬编码仓库地址）
        self.assertEqual(container['image'], 'label-studio:latest')
        # 保留镜像 ENTRYPOINT（迁移/初始化），uwsgi 是 args 参数 token 而非可执行
        self.assertEqual(container['args'], ['label-studio-uwsgi'])
        self.assertNotIn('command', container)
        env_names = {e['name'] for e in container['env']}
        self.assertTrue({'DJANGO_DB', 'POSTGRE_HOST', 'POSTGRE_PASSWORD',
                         'SECRET_KEY', 'LABEL_STUDIO_HOST'} <= env_names)
        # uwsgi.ini http-socket 监听 8000
        self.assertEqual(container['ports'][0]['containerPort'], 8000)

    def test_nginx_sidecar_serves_static_and_subpath(self):
        # uwsgi 只跑 Django，静态资源与 /react-app 由镜像内 nginx 托管；子路径重写也在 nginx 入口脚本里
        dep = [d for d in self.docs if d.get('kind') == 'Deployment'][0]
        containers = dep['spec']['template']['spec']['containers']
        self.assertEqual([c['name'] for c in containers], ['labelstudio-app', 'labelstudio-nginx'])
        nginx = containers[1]
        self.assertEqual(nginx['image'], 'label-studio:latest')
        self.assertEqual(nginx['args'], ['nginx'])
        self.assertEqual(nginx['ports'][0]['containerPort'], 8085)
        self.assertIn('LABEL_STUDIO_HOST', {e['name'] for e in nginx['env']})

    def test_secret_key_from_secret(self):
        dep = [d for d in self.docs if d.get('kind') == 'Deployment'][0]
        container = dep['spec']['template']['spec']['containers'][0]
        secret_env = [e for e in container['env'] if e['name'] == 'SECRET_KEY'][0]
        self.assertEqual(secret_env['valueFrom']['secretKeyRef']['name'], 'labelstudio-secrets')

    def test_pvc_mounted(self):
        dep = [d for d in self.docs if d.get('kind') == 'Deployment'][0]
        spec = dep['spec']['template']['spec']
        self.assertEqual(spec['volumes'][0]['persistentVolumeClaim']['claimName'], 'labelstudio-data')
        self.assertEqual(spec['containers'][0]['volumeMounts'][0]['mountPath'], '/label-studio/data')
        pvc = [d for d in self.docs if d.get('kind') == 'PersistentVolumeClaim'][0]
        self.assertEqual(pvc['metadata']['name'], 'labelstudio-data')

    def test_service_aligns_istio_proxy(self):
        svc = [d for d in self.docs if d.get('kind') == 'Service'][0]
        # 对齐 install/kubernetes/virtual.yaml kubeflow-labelstudio 的 destination
        self.assertEqual(svc['metadata']['name'], 'labelstudio')
        self.assertEqual(svc['metadata']['namespace'], 'kubeflow')
        self.assertEqual(svc['spec']['ports'][0]['port'], 8080)
        # 流量进 nginx 侧车（静态资源 + 子路径），再由其反代同 Pod 的 uwsgi:8000
        self.assertEqual(svc['spec']['ports'][0]['targetPort'], 8085)


if __name__ == '__main__':
    unittest.main()
