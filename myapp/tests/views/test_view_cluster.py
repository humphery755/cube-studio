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


def _touch_kubeconfigs(kube_root):
    # 探活前会校验 kubeconfig 文件存在，测试落空占位文件（内容不会被读取）
    for name in ("dev-kubeconfig", "prod2-kubeconfig"):
        open(os.path.join(kube_root, name), "w").close()


class TestViewCluster(unittest.TestCase):

    def test_cluster_list_uses_each_cluster_kubeconfig(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            _touch_kubeconfigs(kube_root)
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
            _touch_kubeconfigs(kube_root)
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
            _touch_kubeconfigs(kube_root)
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
            _touch_kubeconfigs(kube_root)
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=ConnectionError("connection refused")), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_probe("dev")
            self.assertIn("dev", cluster_logs.output[0])
            self.assertFalse(out["reachable"])
            self.assertEqual(out["nodes"], [])

    def test_cluster_probe_unreachable_when_get_node_fails(self):
        # 真实 get_node 默认吞连接错误返回 []，view 必须走 raise_on_error 契约才能把宕机集群标成不可达
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            _touch_kubeconfigs(kube_root)
            def fake_k8s(file_path=None, cluster_name=""):
                k = mock.Mock()
                def get_node(**kw):
                    if kw.get('raise_on_error'):
                        raise ConnectionError("connection refused")
                    return []
                k.get_node = get_node
                return k
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_probe("dev")
            self.assertIn("dev", cluster_logs.output[0])
            self.assertFalse(out["reachable"])
            self.assertEqual(out["nodes"], [])

    def test_cluster_list_missing_kubeconfig_marks_unreachable(self):
        # kubeconfig 为空/文件不存在时不能构造 K8s（会回退探测到别的集群），直接标不可达
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            clusters = {"empty": {"NAME":"empty","KUBECONFIG":"","HOST":"10.0.0.3"},
                        "missing": {"NAME":"missing","KUBECONFIG":os.path.join(kube_root,"nope-kubeconfig"),"HOST":"10.0.0.4"}}
            with mock.patch("myapp.views.view_cluster.K8s") as k8s_cls, \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: clusters if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_list()
            k8s_cls.assert_not_called()
            self.assertEqual([(item["reachable"], item["node_count"]) for item in out], [(False, 0), (False, 0)])
            self.assertEqual(len(cluster_logs.output), 2)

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

    def test_cluster_kubeconfig_root_falls_back_when_common_dir_is_root(self):
        # 互不相干目录的公共前缀是 /，不能当 kubeconfig 落盘根目录，回退 KUBECONFIG_ROOT
        clusters = {"a": {"NAME":"a","KUBECONFIG": "/data/kc-a/a-kubeconfig"},
                    "b": {"NAME":"b","KUBECONFIG": "/opt/kc-b/b-kubeconfig"}}
        with mock.patch.object(conf, "get", side_effect=lambda k,d=None: clusters if k=="CLUSTERS" else "/data/kubeconfig"):
            from myapp.views.view_cluster import _cluster_kubeconfig_root
            self.assertEqual(_cluster_kubeconfig_root(), "/data/kubeconfig")


if __name__ == '__main__':
    unittest.main()
