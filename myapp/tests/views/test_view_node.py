import os
import sys
import tempfile
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_cluster.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from types import SimpleNamespace
from unittest import mock

from flask import g
from myapp import app, conf
from myapp.views.view_node import _node_to_row, Node_View, NODE_LABEL_KEYS


def _mk_clusters(kube_root):
    return {"dev": {"NAME":"dev","KUBECONFIG":os.path.join(kube_root,"dev-kubeconfig"),"HOST":"127.0.0.1"},
            "prod2": {"NAME":"prod2","KUBECONFIG":os.path.join(kube_root,"prod2-kubeconfig"),"HOST":"10.0.0.2"}}


def _touch_kubeconfigs(kube_root):
    # K8s 构造前校验 kubeconfig 存在且非空（K8s 已 mock，内容不会被解析）
    for name in ("dev-kubeconfig", "prod2-kubeconfig"):
        with open(os.path.join(kube_root, name), "w") as f:
            f.write("placeholder")


def _mk_k8s(nodes, label_calls=None):
    k = mock.Mock()
    k.v1 = mock.Mock()
    k.v1.list_node.return_value = SimpleNamespace(items=nodes)
    def patch_node(name, body):
        if label_calls is not None:
            label_calls.append((name, body))
    k.v1.patch_node = patch_node
    return k


def _mk_node(name="node-1", labels=None, taints=None, capacity=None, allocatable=None, ready=True):
    meta = SimpleNamespace(name=name, labels=labels or {})
    spec = SimpleNamespace(taints=taints or [])
    cond = SimpleNamespace(type="Ready", status="True") if ready else SimpleNamespace(type="Ready", status="False")
    status = SimpleNamespace(
        conditions=[cond],
        capacity=capacity or {"cpu":"8","memory":"32Gi","nvidia.com/gpu":"2"},
        allocatable=allocatable or {"cpu":"7","memory":"30Gi","nvidia.com/gpu":"2"},
    )
    return SimpleNamespace(metadata=meta, spec=spec, status=status)


class TestNodeRow(unittest.TestCase):

    def test_node_row_captures_roles_labels_taints_and_resources(self):
        node = _mk_node(
            name="gpu-01",
            labels={"node-role.kubernetes.io/worker":"", "org":"ai","gpu-type":"V100","share":"true"},
            taints=[SimpleNamespace(key="dedicated", value="gpu", effect="NoSchedule")],
        )
        row = _node_to_row(node)
        self.assertEqual(row["name"], "gpu-01")
        self.assertIn("worker", row["roles"])
        self.assertEqual(row["labels"]["org"], "ai")
        self.assertEqual(row["taints"], [{"key":"dedicated","value":"gpu","effect":"NoSchedule"}])
        self.assertEqual(row["status"], "Ready")
        self.assertEqual(row["cpu_alloc"], "7")
        self.assertEqual(row["cpu_capacity"], "8")
        self.assertEqual(row["gpu_alloc"], "2")

    def test_node_row_defaults_roles_and_ready_status(self):
        row = _node_to_row(_mk_node(name="plain", labels={}, ready=False))
        self.assertTrue(any(r == "worker" for r in row["roles"]))
        self.assertEqual(row["status"], "NotReady")


class TestNodeList(unittest.TestCase):

    def test_node_list_returns_rows_from_k8s(self):
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            _touch_kubeconfigs(kube_root)
            with app.app_context():
                with mock.patch("myapp.views.view_node.K8s", side_effect=lambda fp=None, cluster_name="": _mk_k8s([_mk_node(name="a1")])), \
                     mock.patch.object(conf, "get", side_effect=lambda k, d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d), \
                     mock.patch("myapp.views.view_node.g") as gm:
                    gm.user.is_admin.return_value = True
                    out = Node_View().node_list()
        by_name = {r["name"]: r for cluster in out for r in cluster["nodes"]}
        self.assertIn("a1", by_name)
        self.assertEqual(by_name["a1"]["cpu_alloc"], "7")

    def test_node_list_denies_non_admin(self):
        with app.test_request_context(), \
             mock.patch("myapp.views.view_node.K8s") as k8s_cls:
            g.user = mock.Mock()
            g.user.is_admin.return_value = False
            res = Node_View().node_list()
        self.assertEqual(res["ok"], False)
        k8s_cls.assert_not_called()

    def test_node_list_marks_unreachable_cluster_and_keeps_rest(self):
        nodes = [_mk_node(name="a1")]
        def fake_k8s(fp=None, cluster_name=""):
            if fp and fp.endswith("dev-kubeconfig"):
                raise ConnectionError("boom")
            return _mk_k8s(nodes)
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            _touch_kubeconfigs(kube_root)
            with app.app_context():
                with mock.patch("myapp.views.view_node.K8s", side_effect=fake_k8s), \
                     mock.patch.object(conf, "get", side_effect=lambda k, d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d), \
                     mock.patch("myapp.views.view_node.g") as gm:
                    gm.user.is_admin.return_value = True
                    out = Node_View().node_list()
        by_name = {r["name"]: r for r in out}
        self.assertEqual(by_name["dev"]["reachable"], False)
        self.assertEqual(by_name["prod2"]["reachable"], True)
        self.assertEqual(len(by_name["prod2"]["nodes"]), 1)


class TestNodeLabelEdit(unittest.TestCase):

    def test_node_labels_whitelist_keys_and_patches(self):
        calls = []
        with app.test_request_context(json={"cluster":"dev", "name":"a1", "labels":{"org":"ai","gpu-type":"V100","share":"true","train":"true","rdma":"false","vgpu":"true"}}), \
             mock.patch("myapp.views.view_node.K8s", side_effect=lambda fp=None, cluster_name="": _mk_k8s([], calls)), \
             mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters("/tmp/kc") if k=="CLUSTERS" else d):
            g.user = mock.Mock()
            g.user.is_admin.return_value = True
            res = Node_View().node_labels()
        self.assertTrue(res["ok"])
        name, body = calls[0]
        self.assertEqual(name, "a1")
        self.assertEqual(body["metadata"]["labels"]["org"], "ai")

    def test_node_labels_rejects_non_whitelist_key(self):
        with app.test_request_context(json={"cluster":"dev", "name":"a1", "labels":{"evil-key":"x"}}), \
             mock.patch("myapp.views.view_node.K8s") as k8s_cls, \
             mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters("/tmp/kc") if k=="CLUSTERS" else d):
            g.user = mock.Mock()
            g.user.is_admin.return_value = True
            res = Node_View().node_labels()
        self.assertFalse(res["ok"])
        k8s_cls.assert_not_called()

    def test_node_labels_denies_non_admin_before_any_patch(self):
        calls = []
        with app.test_request_context(json={"cluster":"dev", "name":"a1", "labels":{"org":"ai"}}), \
             mock.patch("myapp.views.view_node.K8s", side_effect=lambda fp=None, cluster_name="": _mk_k8s([], calls)), \
             mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters("/tmp/kc") if k=="CLUSTERS" else d):
            g.user = mock.Mock()
            g.user.is_admin.return_value = False
            res = Node_View().node_labels()
        self.assertFalse(res["ok"])
        self.assertEqual(calls, [])

    def test_taint_edit_not_exposed(self):
        # G2-1 设计记后续：taint 管理不提供编辑端点
        self.assertFalse(hasattr(Node_View(), "node_taints"))


if __name__ == '__main__':
    unittest.main()