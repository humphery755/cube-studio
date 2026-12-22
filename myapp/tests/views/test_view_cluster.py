import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_service_pipeline_template.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import tempfile
from types import SimpleNamespace
from unittest import mock

# patch g 需在应用上下文内进行（werkzeug LocalProxy 在上下文外取值会抛 RuntimeError）
from flask import g
from myapp import app, conf
from myapp.models.model_team import Project
from myapp.views.view_cluster import _validate_cluster_name, _cluster_kubeconfig_path, _cluster_referenced


def _mk_clusters(kube_root):
    return {"dev": {"NAME":"dev","KUBECONFIG":os.path.join(kube_root,"dev-kubeconfig"),
                    "HOST":"127.0.0.1","SERVICE_DOMAIN":"s.local"},
            "prod2": {"NAME":"prod2","KUBECONFIG":os.path.join(kube_root,"prod2-kubeconfig"),"HOST":"10.0.0.2"}}


def _touch_kubeconfigs(kube_root):
    # 探活前会校验 kubeconfig 文件存在且内容非空（空内容会被标不可达），测试落非空占位文件（K8s 已 mock，内容不会被解析）
    for name in ("dev-kubeconfig", "prod2-kubeconfig"):
        with open(os.path.join(kube_root, name), "w") as f:
            f.write("placeholder")


# 伪造 kubeconfig 内容：模拟 PyYAML 解析非法 kubeconfig 时异常串带上出错行原文
_LEAK_KUBECONFIG = "apiVersion: v1\n  bad-indent: token-LEAK-456"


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
                    raise ConnectionError("load_kube_config failed: " + _LEAK_KUBECONFIG)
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
            # 异常串可能带上 kubeconfig 原文，日志只能留异常类型名
            for record in cluster_logs.records:
                self.assertIn("ConnectionError", record.getMessage())
                self.assertNotIn(_LEAK_KUBECONFIG, record.getMessage())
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
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=ConnectionError("load_kube_config failed: " + _LEAK_KUBECONFIG)), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_probe("dev")
            self.assertIn("dev", cluster_logs.output[0])
            # 异常串可能带上 kubeconfig 原文，日志只能留异常类型名
            for record in cluster_logs.records:
                self.assertIn("ConnectionError", record.getMessage())
                self.assertNotIn(_LEAK_KUBECONFIG, record.getMessage())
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
                        raise ConnectionError("load_kube_config failed: " + _LEAK_KUBECONFIG)
                    return []
                k.get_node = get_node
                return k
            with mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s), \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: _mk_clusters(kube_root) if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_probe("dev")
            self.assertIn("dev", cluster_logs.output[0])
            # 异常串可能带上 kubeconfig 原文，日志只能留异常类型名
            for record in cluster_logs.records:
                self.assertIn("ConnectionError", record.getMessage())
                self.assertNotIn(_LEAK_KUBECONFIG, record.getMessage())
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

    def test_cluster_list_blank_kubeconfig_content_marks_unreachable(self):
        # 存在但全空白的 kubeconfig 会让 K8s 回退探测集群内配置（prod pod 内把宿主集群节点报成本集群），标不可达
        with tempfile.TemporaryDirectory() as d:
            kube_root = os.path.join(d, "kc"); os.makedirs(kube_root)
            with open(os.path.join(kube_root, "dev-kubeconfig"), "w") as f:
                f.write("  \n\t\n")
            clusters = {"dev": {"NAME":"dev","KUBECONFIG":os.path.join(kube_root,"dev-kubeconfig"),"HOST":"10.0.0.1"}}
            with mock.patch("myapp.views.view_cluster.K8s") as k8s_cls, \
                 mock.patch.object(conf, "get", side_effect=lambda k,d=None: clusters if k=="CLUSTERS" else d):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    out = Cluster_View().cluster_list()
            k8s_cls.assert_not_called()
            self.assertEqual([(item["reachable"], item["node_count"]) for item in out], [(False, 0)])
            self.assertEqual(len(cluster_logs.output), 1)
            self.assertIn("dev", cluster_logs.output[0])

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


class TestClusterAddEdit(unittest.TestCase):

    def test_valid_name_ok(self):
        ok, reason = _validate_cluster_name("prod2-qa")
        assert ok and reason == ""

    def test_name_with_slash_rejected(self):
        ok, reason = _validate_cluster_name("a/b")
        assert not ok  # 文件名注入防护

    def test_name_duplicate_rejected(self):
        ok, _ = _validate_cluster_name("dev", existing={"dev"})
        assert not ok

    def test_add_writes_file_then_probe_fail_rolls_back(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = _cluster_kubeconfig_path(root, "newclu")
            def bad_k8s(file_path=None, cluster_name=""):
                assert file_path == p
                raise Exception("boom")
            # patch 模块级 g（LocalProxy）必须先有应用上下文，_do_add 本身不读 g；
            # assertLogs 收走预期探活失败日志，保持 stderr 干净
            with app.app_context():
                with self.assertLogs('myapp.views.view_cluster', level='ERROR'):
                    with mock.patch("myapp.views.view_cluster.K8s", side_effect=bad_k8s), \
                         mock.patch("myapp.views.view_cluster.g") as gm:
                        gm.user.is_admin.return_value = True
                        from myapp.views.view_cluster import Cluster_View
                        cv = Cluster_View()
                        res = cv._do_add({"name":"newclu","host":"10.0.0.9","kubeconfig":"dummy-config-content"}, root)
            assert res["ok"] is False
            assert not os.path.exists(p)  # 探活失败即回滚删除

    def test_cluster_add_denies_non_admin_before_any_effect(self):
        # 权限门禁先行：拒绝时不落盘、不构造 K8s
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            with app.test_request_context(json={"name":"newclu","host":"10.0.0.9","kubeconfig":"secret-content"}), \
                 mock.patch.dict(conf, {"CLUSTERS": _mk_clusters(root)}), \
                 mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
                g.user = mock.Mock()
                g.user.is_admin.return_value = False
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_add()
            self.assertFalse(res["ok"])
            k8s_cls.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(root, "newclu-kubeconfig")))

    def test_add_rejects_empty_kubeconfig_before_write(self):
        # 空 kubeconfig 会让 K8s 回退探测集群内配置，登记前必须拒收（不落盘、不探活）
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            with mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View()._do_add({"name":"newclu","host":"10.0.0.9","kubeconfig":"  \n"}, root)
            self.assertFalse(res["ok"])
            k8s_cls.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(root, "newclu-kubeconfig")))

    def test_add_rejects_non_string_kubeconfig_before_write(self):
        # null/dict 穿过空检查会在写盘时抛 TypeError 留下空孤儿文件，登记前必须拒收
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            with mock.patch.dict(conf, {"CLUSTERS": {}}), \
                 mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
                from myapp.views.view_cluster import Cluster_View
                res_none = Cluster_View()._do_add({"name":"newclu","host":"10.0.0.9","kubeconfig":None}, root)
                res_dict = Cluster_View()._do_add({"name":"newclu","host":"10.0.0.9","kubeconfig":{"apiVersion":"v1"}}, root)
            self.assertFalse(res_none["ok"])
            self.assertFalse(res_dict["ok"])
            k8s_cls.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(root, "newclu-kubeconfig")))

    def test_add_rejects_blank_host_before_write(self):
        # host 缺省/空白会注册成 HOST=''，击穿消费方 .get('HOST', request.host) 的默认链接前缀
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            with mock.patch.dict(conf, {"CLUSTERS": {}}), \
                 mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
                from myapp.views.view_cluster import Cluster_View
                res_missing = Cluster_View()._do_add({"name":"newclu","kubeconfig":"apiVersion: v1"}, root)
                res_blank = Cluster_View()._do_add({"name":"newclu","kubeconfig":"apiVersion: v1","host":"  \n"}, root)
            self.assertFalse(res_missing["ok"])
            self.assertFalse(res_blank["ok"])
            k8s_cls.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(root, "newclu-kubeconfig")))

    def test_cluster_add_success_writes_file_and_runtime_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            clusters = _mk_clusters(root)
            _touch_kubeconfigs(root)
            def fake_k8s(file_path=None, cluster_name=""):
                assert file_path == os.path.join(root, "newclu-kubeconfig")
                k = mock.Mock()
                def get_node(**kw):
                    assert kw.get("raise_on_error") is True  # 探活必须走真值契约
                    return []
                k.get_node = get_node
                return k
            with app.test_request_context(json={"name":"newclu","host":"10.0.0.9","kubeconfig":"apiVersion: v1\nkind: Config"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters}), \
                 mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_add()
            p = os.path.join(root, "newclu-kubeconfig")
            self.assertTrue(res["ok"])
            with open(p) as f:
                self.assertEqual(f.read(), "apiVersion: v1\nkind: Config")
            self.assertEqual(clusters["newclu"], {"NAME":"newclu","KUBECONFIG":p,"HOST":"10.0.0.9"})
            self.assertEqual(res["config_manual_steps"],
                             "手动持久化步骤：在 config.py 的 CLUSTERS 补该键 + 重建 configmap kubernetes-config(infra/pipeline/automl 三 ns) + 为新集群部署 kubeflow-watch(ENVIRONMENT=该集群名)。")

    def test_edit_requires_existing_cluster(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            with mock.patch.dict(conf, {"CLUSTERS": {}}), \
                 mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View()._do_add({"name":"ghost","host":"10.0.0.1","kubeconfig":"x"}, root, replace=True)
            self.assertFalse(res["ok"])
            k8s_cls.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(root, "ghost-kubeconfig")))

    def test_edit_success_updates_file_and_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "dev-kubeconfig")
            with open(p, "w") as f:
                f.write("old-content")
            clusters = _mk_clusters(root)
            def fake_k8s(file_path=None, cluster_name=""):
                k = mock.Mock()
                def get_node(**kw):
                    assert kw.get("raise_on_error") is True
                    return []
                k.get_node = get_node
                return k
            with mock.patch.dict(conf, {"CLUSTERS": clusters}), \
                 mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s):
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View()._do_add({"name":"dev","host":"10.0.0.7","kubeconfig":"new-content"}, root, replace=True)
            self.assertTrue(res["ok"])
            with open(p) as f:
                self.assertEqual(f.read(), "new-content")
            # 编辑只覆盖 NAME/KUBECONFIG/HOST 三键，消费方在用的 SERVICE_DOMAIN 存活
            self.assertEqual(clusters["dev"],
                             {"NAME":"dev","KUBECONFIG":p,"HOST":"10.0.0.7","SERVICE_DOMAIN":"s.local"})

    def test_edit_probe_fail_restores_pre_edit_kubeconfig(self):
        # 编辑失败必须恢复编辑前的 kubeconfig 文件内容，不留下指向坏集群的文件
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "dev-kubeconfig")
            with open(p, "w") as f:
                f.write("old-valid-content")
            clusters = _mk_clusters(root)
            class YamlParseError(Exception):
                pass
            def leaking_k8s(file_path=None, cluster_name=""):
                # 模拟 PyYAML 解析非法 kubeconfig：异常串会带上出错行原文
                raise YamlParseError('while scanning a simple key\n  in "<file>", line 2, column 1:\n    new-bad-content')
            with mock.patch.dict(conf, {"CLUSTERS": clusters}), \
                 mock.patch("myapp.views.view_cluster.K8s", side_effect=leaking_k8s):
                from myapp.views.view_cluster import Cluster_View
                with self.assertLogs('myapp.views.view_cluster', level='ERROR') as cluster_logs:
                    res = Cluster_View()._do_add({"name":"dev","host":"10.0.0.8","kubeconfig":"new-bad-content"}, root, replace=True)
            self.assertFalse(res["ok"])
            with open(p) as f:
                self.assertEqual(f.read(), "old-valid-content")
            # 异常串可能带上 kubeconfig 原文，日志与响应都只能留异常类型名
            self.assertIn("YamlParseError", res["message"])
            self.assertNotIn("new-bad-content", res["message"])
            for record in cluster_logs.records:
                self.assertIn("YamlParseError", record.getMessage())
                self.assertNotIn("new-bad-content", record.getMessage())
            self.assertEqual(clusters["dev"]["HOST"], "127.0.0.1")  # 失败不动运行时配置
            self.assertIn("dev", cluster_logs.output[0])

    def test_cluster_add_rejects_when_no_usable_kubeconfig_root(self):
        # 无可用 kubeconfig 目录时拒绝登记，禁止把 kubeconfig 写进工作目录或 /
        with app.test_request_context(json={"name":"newclu","host":"10.0.0.9","kubeconfig":"content"}), \
             mock.patch.object(conf, "get", side_effect=lambda k,d=None: {} if k=="CLUSTERS" else d), \
             mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
            g.user = mock.Mock()
            g.user.is_admin.return_value = True
            from myapp.views.view_cluster import Cluster_View
            res = Cluster_View().cluster_add()
        self.assertFalse(res["ok"])
        k8s_cls.assert_not_called()

    def test_cluster_edit_denies_non_admin_before_any_effect(self):
        # 权限门禁先行：拒绝时不落盘、不构造 K8s
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "dev-kubeconfig")
            with open(p, "w") as f:
                f.write("old-content")
            clusters = _mk_clusters(root)
            with app.test_request_context(json={"name":"dev","host":"10.0.0.7","kubeconfig":"new-content"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters}), \
                 mock.patch("myapp.views.view_cluster.K8s") as k8s_cls:
                g.user = mock.Mock()
                g.user.is_admin.return_value = False
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_edit()
            self.assertFalse(res["ok"])
            k8s_cls.assert_not_called()
            with open(p) as f:
                self.assertEqual(f.read(), "old-content")

    def test_cluster_edit_success_merges_runtime_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "dev-kubeconfig")
            with open(p, "w") as f:
                f.write("old-content")
            clusters = _mk_clusters(root)
            def fake_k8s(file_path=None, cluster_name=""):
                assert file_path == p
                k = mock.Mock()
                def get_node(**kw):
                    assert kw.get("raise_on_error") is True
                    return []
                k.get_node = get_node
                return k
            with app.test_request_context(json={"name":"dev","host":"10.0.0.7","kubeconfig":"new-content"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters}), \
                 mock.patch("myapp.views.view_cluster.K8s", side_effect=fake_k8s):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_edit()
            self.assertTrue(res["ok"])
            with open(p) as f:
                self.assertEqual(f.read(), "new-content")
            # 端点级验证编辑合并：SERVICE_DOMAIN 等消费方在用的键存活
            self.assertEqual(clusters["dev"],
                             {"NAME":"dev","KUBECONFIG":p,"HOST":"10.0.0.7","SERVICE_DOMAIN":"s.local"})


class TestClusterDelete(unittest.TestCase):

    def test_delete_removes_file(self):
        # 外层隔离进程级 conf：删除成功会 pop 运行时配置，测试结束后必须原样恢复
        with mock.patch.dict(conf, {"CLUSTERS": {}, "ENVIRONMENT": "prod2"}):
            with tempfile.TemporaryDirectory() as d:
                root=os.path.join(d,"kc"); os.makedirs(root)
                p=_cluster_kubeconfig_path(root,"old"); open(p,"w").write("x")
                with app.app_context():
                    with mock.patch("myapp.views.view_cluster.g") as gm, \
                         mock.patch("myapp.views.view_cluster._cluster_kubeconfig_root", return_value=root), \
                         mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
                        gm.user.is_admin.return_value=True
                        from myapp.views.view_cluster import Cluster_View
                        cv=Cluster_View(); res=cv.cluster_delete(name="old")
                assert res["ok"] is True and not os.path.exists(p)

    def test_delete_referenced_rejected(self):
        # 外层隔离进程级 conf：环境变量缺省时 ENVIRONMENT='dev'，不隔离会先撞 ENVIRONMENT 守卫令引用检查空转
        with mock.patch.dict(conf, {"CLUSTERS": {}, "ENVIRONMENT": "prod2"}):
            with app.app_context():
                with mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=True) as ref, \
                     mock.patch("myapp.views.view_cluster.g") as gm:
                    gm.user.is_admin.return_value=True
                    from myapp.views.view_cluster import Cluster_View
                    res=Cluster_View().cluster_delete(name="dev")
                assert res["ok"] is False
                ref.assert_called_once_with("dev")  # 拒绝必须来自引用保护，而非守卫分支

    def test_cluster_delete_denies_non_admin_before_any_effect(self):
        # 真实 g 的权限门禁：拒绝时不查引用、不删文件、不下线运行时配置
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "dev-kubeconfig")
            with open(p, "w") as f:
                f.write("secret-content")
            clusters = _mk_clusters(root)
            with app.test_request_context(json={"name":"dev"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced") as ref:
                g.user = mock.Mock()
                g.user.is_admin.return_value = False
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertFalse(res["ok"])
            ref.assert_not_called()
            self.assertTrue(os.path.exists(p))
            self.assertIn("dev", clusters)

    def test_cluster_delete_success_with_admin_g(self):
        # 真实 g 的管理员删除：删受控文件 + 下线运行时配置 + message 带手动持久化步骤
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "dev-kubeconfig")
            with open(p, "w") as f:
                f.write("secret-content")
            clusters = _mk_clusters(root)
            with app.test_request_context(json={"name":"dev"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertTrue(res["ok"])
            self.assertFalse(os.path.exists(p))
            self.assertNotIn("dev", clusters)
            self.assertIn("手动持久化步骤", res["message"])
            self.assertIn("kubeflow-watch", res["message"])

    def test_cluster_delete_refuses_environment_cluster_before_reference_check(self):
        # 运行环境所在集群是 py_k8s 无参构造时的回退来源，删除直接拒绝
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            clusters = _mk_clusters(root)
            with app.test_request_context(json={"name":"prod2"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced") as ref:
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertFalse(res["ok"])
            ref.assert_not_called()
            self.assertIn("prod2", clusters)

    def test_cluster_delete_refuses_kubeconfig_outside_controlled_root(self):
        # 运行时配置指向受控目录之外：不物理删除任意路径的凭证文件，交运维手动清理
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(d, "outside", "dev-kubeconfig")
            os.makedirs(os.path.dirname(p))
            with open(p, "w") as f:
                f.write("secret-content")
            clusters = {"dev": {"NAME":"dev","KUBECONFIG":p,"HOST":"127.0.0.1"}}
            with app.test_request_context(json={"name":"dev"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_kubeconfig_root", return_value=root), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertFalse(res["ok"])
            self.assertTrue(os.path.exists(p))
            self.assertIn("dev", clusters)

    def test_cluster_delete_removes_orphan_file_via_fallback_path(self):
        # 运行时配置已无该键的孤儿 kubeconfig：按受控目录回退路径清理
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            p = os.path.join(root, "orphan-kubeconfig")
            with open(p, "w") as f:
                f.write("x")
            with app.test_request_context(json={"name":"orphan"}), \
                 mock.patch.dict(conf, {"CLUSTERS": {}, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_kubeconfig_root", return_value=root), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertTrue(res["ok"])
            self.assertFalse(os.path.exists(p))

    def test_cluster_delete_does_not_create_dir_for_orphan(self):
        # 删除路径不创建任何东西：根目录不存在时无文件可删，返回 ok 且不留下新建空目录
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc-missing")
            with app.test_request_context(json={"name":"orphan"}), \
                 mock.patch.dict(conf, {"CLUSTERS": {}, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_kubeconfig_root", return_value=root), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertTrue(res["ok"])
            self.assertFalse(os.path.exists(root))

    def test_cluster_delete_missing_file_still_pops_runtime_config(self):
        # kubeconfig 文件本就不存在：仍下线运行时配置并返回 ok，message 说明情况
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "kc"); os.makedirs(root)
            clusters = _mk_clusters(root)
            with app.test_request_context(json={"name":"dev"}), \
                 mock.patch.dict(conf, {"CLUSTERS": clusters, "ENVIRONMENT": "prod2"}), \
                 mock.patch("myapp.views.view_cluster._cluster_referenced", return_value=False):
                g.user = mock.Mock()
                g.user.is_admin.return_value = True
                from myapp.views.view_cluster import Cluster_View
                res = Cluster_View().cluster_delete()
            self.assertTrue(res["ok"])
            self.assertNotIn("dev", clusters)
            self.assertIn("不存在", res["message"])

    def test_cluster_delete_rejects_invalid_name_before_any_effect(self):
        # 非法集群名算不出受控路径（防路径穿越），直接拒绝
        with app.test_request_context(json={"name":"../evil"}), \
             mock.patch("myapp.views.view_cluster._cluster_referenced") as ref:
            g.user = mock.Mock()
            g.user.is_admin.return_value = True
            from myapp.views.view_cluster import Cluster_View
            res = Cluster_View().cluster_delete()
        self.assertFalse(res["ok"])
        ref.assert_not_called()


class TestClusterReferenced(unittest.TestCase):

    def test_matches_project_expand_cluster(self):
        from myapp.views.view_cluster import _cluster_referenced
        rows = [SimpleNamespace(expand='{"cluster": "prod", "org": "a"}', name="proj-a"),
                SimpleNamespace(expand='{"cluster": "dev"}', name="proj-b")]
        with mock.patch("myapp.views.view_cluster.db") as db_mock:
            db_mock.session.query.return_value.filter.return_value.all.return_value = rows
            self.assertTrue(_cluster_referenced("dev"))
            # 服务端过滤：查询对象是 Project，type=org 在 SQL 层过滤，非 org 行不进应用层
            db_mock.session.query.assert_called_once_with(Project)
            (where,) = db_mock.session.query.return_value.filter.call_args[0]
            self.assertEqual(where.right.value, "org")

    def test_no_match_returns_false(self):
        from myapp.views.view_cluster import _cluster_referenced
        rows = [SimpleNamespace(expand='{"cluster": "prod"}', name="proj-a"),
                SimpleNamespace(expand='{"org": "public"}', name="proj-b"),
                SimpleNamespace(expand='', name="proj-c"),
                SimpleNamespace(expand=None, name="proj-d")]
        with mock.patch("myapp.views.view_cluster.db") as db_mock:
            db_mock.session.query.return_value.filter.return_value.all.return_value = rows
            self.assertFalse(_cluster_referenced("dev"))

    def test_malformed_expand_blocks_delete_with_error_log(self):
        # expand 损坏无法核实引用：删除是破坏性操作，按被引用处理并记 ERROR（带项目组名）
        from myapp.views.view_cluster import _cluster_referenced
        bad = SimpleNamespace(expand='{"cluster": ', name="proj-bad")
        with mock.patch("myapp.views.view_cluster.db") as db_mock:
            db_mock.session.query.return_value.filter.return_value.all.return_value = [bad]
            with self.assertLogs('myapp.views.view_cluster', level='ERROR') as logs:
                self.assertTrue(_cluster_referenced("dev"))
        self.assertIn("proj-bad", logs.output[0])

    def test_non_dict_expand_blocks_delete_with_error_log(self):
        # expand 解析成非 dict（取不到 cluster 键）同样视为无法核实，按被引用保护
        from myapp.views.view_cluster import _cluster_referenced
        arr = SimpleNamespace(expand='[1, 2]', name="proj-arr")
        with mock.patch("myapp.views.view_cluster.db") as db_mock:
            db_mock.session.query.return_value.filter.return_value.all.return_value = [arr]
            with self.assertLogs('myapp.views.view_cluster', level='ERROR') as logs:
                self.assertTrue(_cluster_referenced("dev"))
        self.assertIn("proj-arr", logs.output[0])


if __name__ == '__main__':
    unittest.main()
