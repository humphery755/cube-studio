import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_cluster.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from myapp import app, conf
from myapp.exceptions import MyappException
from myapp.utils import resource_quota
from myapp.utils.resource_quota import (
    check_parallel_quota,
    get_quota_limits,
    parse_request_resources,
    sum_running_resources,
)


def _pod(name, username, cpu, memory, gpu, org='ai', hold=True, namespace='pipeline'):
    return {
        "name": name,
        "username": username,
        "labels": {"user": username},
        "node_selector": {"org": org},
        "cpu": cpu,
        "memory": memory,
        "gpu": gpu,
        "hold": hold,
        "namespace": namespace,
    }


def _k8s_with_pods(pods):
    k = mock.Mock()
    k.get_pods = lambda namespace=None, cache=False, **kw: [p for p in pods if p["namespace"] == namespace]
    k.exist_hold_resource = lambda pod: pod["hold"]
    k.get_node = lambda **kw: []
    return k


class TestParseRequestResources(unittest.TestCase):

    def test_plain_and_range_and_gpu_type(self):
        self.assertEqual(parse_request_resources("4", "8G", "2"), {"cpu": 4.0, "memory": 8.0, "gpu": 2.0})
        self.assertEqual(parse_request_resources("4~8", "8G", "2(V100)"), {"cpu": 4.0, "memory": 8.0, "gpu": 2.0})
        self.assertEqual(parse_request_resources("", "", ""), {"cpu": 0.0, "memory": 0.0, "gpu": 0.0})


class TestGetQuotaLimits(unittest.TestCase):

    def test_config_defaults(self):
        with mock.patch.dict(conf, {"MAX_PARALLEL_TASK_CPU": 100, "MAX_PARALLEL_TASK_MEM": 500, "MAX_PARALLEL_TASK_GPU": 20}):
            limits = get_quota_limits(None)
        self.assertEqual(limits, {"cpu": 100, "memory": 500, "gpu": 20})

    def test_zero_means_unlimited(self):
        with mock.patch.dict(conf, {"MAX_PARALLEL_TASK_CPU": 0, "MAX_PARALLEL_TASK_MEM": 0, "MAX_PARALLEL_TASK_GPU": 0}):
            limits = get_quota_limits(None)
        self.assertEqual(limits, {"cpu": 0, "memory": 0, "gpu": 0})

    def test_project_expand_override(self):
        project = mock.Mock()
        project.expand = '{"max_parallel_resources": {"cpu": 10, "gpu": 2}}'
        with mock.patch.dict(conf, {"MAX_PARALLEL_TASK_CPU": 100, "MAX_PARALLEL_TASK_MEM": 500, "MAX_PARALLEL_TASK_GPU": 20}):
            limits = get_quota_limits(project)
        # 覆盖键只覆盖出现的资源类型，其余沿用全局默认
        self.assertEqual(limits, {"cpu": 10, "memory": 500, "gpu": 2})

    def test_project_expand_override_zero_disables_that_type(self):
        project = mock.Mock()
        project.expand = '{"max_parallel_resources": {"gpu": 0}}'
        with mock.patch.dict(conf, {"MAX_PARALLEL_TASK_CPU": 100, "MAX_PARALLEL_TASK_MEM": 500, "MAX_PARALLEL_TASK_GPU": 20}):
            limits = get_quota_limits(project)
        self.assertEqual(limits["gpu"], 0)


class TestSumRunningResources(unittest.TestCase):

    def test_sums_only_holding_pods_of_user(self):
        pods = [
            _pod("a", "user1", 4, 8, 2),
            _pod("b", "user1", 2, 4, 1, hold=False),
            _pod("c", "user2", 8, 16, 4),
            _pod("d", "user1", 1, 2, 0, org="other"),
        ]
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=_k8s_with_pods(pods)), \
             mock.patch("myapp.utils.resource_quota._quota_namespaces", return_value=["pipeline", "jupyter"]):
            usage = sum_running_resources(username="user1")
        # hold=False 的 b 不计；user2 的 c 不计；user1 名下 a+d 全算（按用户维度不限 org）
        self.assertEqual(usage, {"cpu": 5.0, "memory": 10.0, "gpu": 2.0})

    def test_sums_by_org_when_dimension_project(self):
        pods = [
            _pod("a", "user1", 4, 8, 2, org="ai"),
            _pod("c", "user2", 8, 16, 4, org="ai"),
            _pod("d", "user1", 1, 2, 0, org="other"),
        ]
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=_k8s_with_pods(pods)), \
             mock.patch("myapp.utils.resource_quota._quota_namespaces", return_value=["pipeline"]), \
             mock.patch.dict(conf, {"PARALLEL_TASK_QUOTA_BY": "project"}):
            usage = sum_running_resources(org="ai")
        self.assertEqual(usage, {"cpu": 12.0, "memory": 24.0, "gpu": 6.0})

    def test_unreachable_cluster_raises_instead_of_silent_pass(self):
        # 系统错误上抛：核算不了资源就显式失败，禁止静默按 0 用量放行
        k = mock.Mock()
        k.get_node = lambda **kw: (_ for _ in ()).throw(ConnectionError("kubeconfig refused"))
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=k):
            with self.assertRaises(ConnectionError):
                sum_running_resources(username="user1")


class TestCheckParallelQuota(unittest.TestCase):

    def test_all_unlimited_short_circuits_without_k8s(self):
        with mock.patch("myapp.utils.resource_quota.K8s") as k8s_cls, \
             mock.patch.dict(conf, {"MAX_PARALLEL_TASK_CPU": 0, "MAX_PARALLEL_TASK_MEM": 0, "MAX_PARALLEL_TASK_GPU": 0}):
            check_parallel_quota("user1", resource_cpu="4", resource_memory="8G", resource_gpu="2")
        k8s_cls.assert_not_called()

    def test_exceed_rejects_with_usage_and_limit_in_message(self):
        pods = [_pod("a", "user1", 8, 16, 4)]
        conf_map = {"MAX_PARALLEL_TASK_CPU": 10, "MAX_PARALLEL_TASK_MEM": 100, "MAX_PARALLEL_TASK_GPU": 4}
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=_k8s_with_pods(pods)), \
             mock.patch("myapp.utils.resource_quota._quota_namespaces", return_value=["pipeline"]), \
             mock.patch.dict(conf, conf_map):
            with self.assertRaises(MyappException) as ctx:
                check_parallel_quota("user1", resource_cpu="4", resource_memory="8G", resource_gpu="1")
        msg = str(ctx.exception)
        # 错误信息必须含当前用量与上限
        self.assertIn("8", msg)
        self.assertIn("4", msg)
        self.assertIn("上限", msg)

    def test_under_limit_passes(self):
        pods = [_pod("a", "user1", 2, 4, 1)]
        conf_map = {"MAX_PARALLEL_TASK_CPU": 10, "MAX_PARALLEL_TASK_MEM": 100, "MAX_PARALLEL_TASK_GPU": 4}
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=_k8s_with_pods(pods)), \
             mock.patch("myapp.utils.resource_quota._quota_namespaces", return_value=["pipeline"]), \
             mock.patch.dict(conf, conf_map):
            check_parallel_quota("user1", resource_cpu="4", resource_memory="8G", resource_gpu="2")

    def test_approve_hook_allowance(self):
        # G2-3 留接口：审批放行钩子返回 True 时不拒绝（G3-3 ENABLE_TASK_APPROVE 后续接入）
        pods = [_pod("a", "user1", 8, 16, 4)]
        conf_map = {"MAX_PARALLEL_TASK_CPU": 10, "MAX_PARALLEL_TASK_MEM": 100, "MAX_PARALLEL_TASK_GPU": 4}
        approved = []
        def hook(pending):
            approved.append((pending["dimension"], dict(pending["usage"]), dict(pending["limits"])))
            return True
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=_k8s_with_pods(pods)), \
             mock.patch("myapp.utils.resource_quota._quota_namespaces", return_value=["pipeline"]), \
             mock.patch.dict(conf, conf_map):
            check_parallel_quota("user1", resource_cpu="4", resource_memory="8G", resource_gpu="1", approve_hook=hook)
        self.assertEqual(len(approved), 1)
        self.assertEqual(approved[0][0], "user")
        self.assertEqual(approved[0][2]["gpu"], 4)

    def test_approve_hook_refusal_still_rejects(self):
        pods = [_pod("a", "user1", 8, 16, 4)]
        conf_map = {"MAX_PARALLEL_TASK_CPU": 10, "MAX_PARALLEL_TASK_MEM": 100, "MAX_PARALLEL_TASK_GPU": 4}
        with mock.patch("myapp.utils.resource_quota.K8s", return_value=_k8s_with_pods(pods)), \
             mock.patch("myapp.utils.resource_quota._quota_namespaces", return_value=["pipeline"]), \
             mock.patch.dict(conf, conf_map):
            with self.assertRaises(MyappException):
                check_parallel_quota("user1", resource_cpu="4", resource_memory="8G", resource_gpu="1",
                                     approve_hook=lambda *a, **k: False)


if __name__ == '__main__':
    unittest.main()