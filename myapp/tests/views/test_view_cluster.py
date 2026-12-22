import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_service_pipeline_template.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import tempfile
from unittest import mock

# patch g 需在应用上下文内进行（werkzeug LocalProxy 在上下文外取值会抛 RuntimeError）
from myapp import app, conf


def _mk_clusters(kube_root):
    return {"dev": {"NAME":"dev","KUBECONFIG":os.path.join(kube_root,"dev-kubeconfig"),
                    "HOST":"127.0.0.1","SERVICE_DOMAIN":"s.local"},
            "prod2": {"NAME":"prod2","KUBECONFIG":os.path.join(kube_root,"prod2-kubeconfig"),"HOST":"10.0.0.2"}}


class TestViewCluster(unittest.TestCase):

    def test_cluster_list_uses_each_cluster_kubeconfig(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            cls = _mk_clusters(kube_root)
            calls = []
            def fake_k8s(file_path=None, cluster_name=""):
                calls.append(file_path)
                k = mock.Mock()
                k.get_node = lambda **kw: [{"hostip":"1.1.1.1","status":True,"cpu":"8","gpu":"1","memory":"16Gi"}]
                return k
            with app.app_context():
                with mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s), \
                     mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d), \
                     mock.patch("myapp.views.view_cluster.g") as gm:
                    gm.user.is_admin.return_value = True
                    from myapp.views.view_cluster import Cluster_View
                    cv = Cluster_View()
                    out = cv.cluster_list()
            assert len(calls) == 2  # 每个集群一个 K8s 实例
            assert len(out) == 2
            assert out[0]["name"] in ("dev","prod2") and out[0]["node_count"] == 1

    def test_cluster_list_marks_unreachable_and_keeps_rest(self):
        # 单集群连接失败：置 reachable=False 且不影响其余集群结果
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            def fake_k8s(file_path=None, cluster_name=""):
                if file_path.endswith("dev-kubeconfig"):
                    raise ConnectionError("connection refused")
                k = mock.Mock()
                k.get_node = lambda **kw: [{"hostip":"10.0.0.2","status":"Ready","cpu":"4","gpu":0,"memory":32}]
                return k
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_list()
            by_name = {item["name"]: item for item in out}
            self.assertEqual(len(out), 2)
            self.assertIn("dev", cluster_logs.output[0])
            self.assertFalse(by_name["dev"]["reachable"])
            self.assertTrue(by_name["prod2"]["reachable"])
            self.assertEqual(by_name["prod2"]["node_count"], 1)

    def test_cluster_probe_returns_node_detail(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            def fake_k8s(file_path=None, cluster_name=""):
                k = mock.Mock()
                k.get_node = lambda **kw: [{"hostip":"10.0.0.9","status":"Ready","cpu":"8","gpu":"2","memory":"64Gi"}]
                return k
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                out = Cluster_View().cluster_probe("prod2")
            self.assertEqual(out["name"], "prod2")
            self.assertTrue(out["reachable"])
            self.assertEqual(out["nodes"], [{"ip":"10.0.0.9","ready":True,"cpu":8.0,"gpu":2.0}])

    def test_cluster_probe_unknown_cluster_marks_unreachable(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            with mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                out = Cluster_View().cluster_probe("ghost")
            self.assertEqual(out, {"name":"ghost","reachable":False,"nodes":[]})

    def test_cluster_probe_marks_unreachable_on_connect_error(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=ConnectionError("connection refused")), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_probe("dev")
            self.assertIn("dev", cluster_logs.output[0])
            self.assertFalse(out["reachable"])
            self.assertEqual(out["nodes"], [])

    def test_cluster_kubeconfig_root_common_parent_dir(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            with mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import _cluster_kubeconfig_root
                self.assertEqual(_cluster_kubeconfig_root(), kube_root)

    def test_cluster_kubeconfig_root_fallback_to_config(self):
        with mock.patch.object(conf, "get", side_effect=lambda k,d=None: {} if k=="CLUSTERS" else d):
            from myapp.views.view_cluster import _cluster_kubeconfig_root
            self.assertEqual(_cluster_kubeconfig_root(), "")


if __name__ == '__main__':
    unittest.main()
