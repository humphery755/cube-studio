import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_cluster.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from flask import g
from myapp import app
from myapp.views.view_total_resource import (
    Total_Resource_ModelView_Api,
    aggregate_rows,
    backfill_used_gpu,
)


def _pod_row(name, org='ai', username='user1', cpu='4/8', memory='8/32', gpu='2', project='team-a'):
    return {
        "cluster": "dev",
        "project": project,
        "resource_group": org,
        "namespace": "pipeline",
        "pod": name,
        "pod_name": name,
        "pod_info": f"dev:pipeline:{org}:{name}",
        "label": {},
        "username": username,
        "node": "10.0.0.1",
        "cpu": cpu,
        "memory": memory,
        "gpu": gpu,
        "used_gpu": '0',
        "start_time": "2026-12-27 10:00:00",
    }


class TestAggregateRows(unittest.TestCase):

    def test_aggregates_by_resource_group_and_pod_count(self):
        rows = [
            _pod_row("a", org="ai", gpu="2"),
            _pod_row("b", org="ai", gpu="4"),
            _pod_row("c", org="other", gpu="1"),
            _pod_row("d", org="ai", gpu="0"),
        ]
        agg = aggregate_rows(rows)
        by_org = {r["resource_group"]: r for r in agg}
        self.assertEqual(by_org["ai"]["pod_count"], 3)
        self.assertEqual(by_org["ai"]["gpu_req"], 6.0)
        self.assertEqual(by_org["other"]["gpu_req"], 1.0)

    def test_resource_key_input_parsing(self):
        # cpu/memory 单元格是 `used/request` 串，聚合取 request 段
        rows = [
            _pod_row("a", org="ai", cpu="2/8", memory="4/32", gpu="2"),
            _pod_row("b", org="ai", cpu="1/8", memory="2/32", gpu="3"),
        ]
        agg = aggregate_rows(rows)
        ai = next(r for r in agg if r["resource_group"] == "ai")
        self.assertEqual(ai["cpu_req"], 16.0)
        self.assertEqual(ai["mem_req"], 64.0)
        self.assertEqual(ai["gpu_req"], 5.0)


class TestBackfillUsedGpu(unittest.TestCase):

    def test_backfills_from_prometheus_metrics(self):
        rows = [
            _pod_row("a", org="ai", gpu="2"),
            _pod_row("b", org="ai", gpu="4"),
        ]
        metrics = {"a": {"gpu": 0.5}, "b": {"gpu": 1.0}}
        with mock.patch("myapp.views.view_total_resource.Prometheus") as prom_cls:
            inst = mock.Mock()
            inst.get_resource_metric.return_value = metrics
            prom_cls.return_value = inst
            backfill_used_gpu(rows)
        self.assertEqual(rows[0]["used_gpu"], "50.0")
        self.assertEqual(rows[1]["used_gpu"], "100.0")

    def test_degradation_text_on_prometheus_failure(self):
        # 查询失败显式降级文案，不静默标 0（规则 8/11）
        rows = [_pod_row("a", org="ai", gpu="2")]
        with mock.patch("myapp.views.view_total_resource.Prometheus") as prom_cls:
            inst = mock.Mock()
            inst.get_resource_metric.side_effect = ConnectionError("prometheus refused")
            prom_cls.return_value = inst
            with self.assertLogs('myapp.views.view_total_resource', level='ERROR'):
                backfill_used_gpu(rows)
        self.assertIn("监控", rows[0]["used_gpu"])
        self.assertNotEqual(rows[0]["used_gpu"], "0")


class TestTotalResourceFilters(unittest.TestCase):

    def _call_query_list(self, args, is_admin, rows):
        with app.test_request_context(query_string=args):
            g.user = mock.Mock()
            g.user.username = 'user1'
            g.user.is_admin.return_value = is_admin
            with mock.patch("myapp.views.view_total_resource.pod_resource", return_value=rows):
                api = Total_Resource_ModelView_Api()
                count, lst = api.query_list('', '', 0, 100, filters=None)
        return count, lst

    def test_admin_filters_by_project_and_user(self):
        rows = [
            _pod_row("a", org="ai", username="user1", project="team-a"),
            _pod_row("b", org="ai", username="user2", project="team-a"),
            _pod_row("c", org="other", username="user1", project="team-b"),
        ]
        count, lst = self._call_query_list(
            {"project": "team-a", "username": "user2"}, True, rows)
        self.assertEqual(count, 1)
        self.assertEqual(lst[0]["pod"], "b")

    def test_admin_filters_by_resource_group(self):
        rows = [
            _pod_row("a", org="ai", username="user1"),
            _pod_row("c", org="other", username="user1"),
        ]
        count, lst = self._call_query_list({"resource_group": "other"}, True, rows)
        self.assertEqual(count, 1)
        self.assertEqual(lst[0]["pod"], "c")

    def test_non_admin_narrows_by_params(self):
        # 非 admin 先限本人，再按参数收窄；传别的用户 → 交集空
        rows = [
            _pod_row("a", org="ai", username="user1"),
            _pod_row("b", org="ai", username="user2"),
        ]
        count, lst = self._call_query_list({"username": "user2"}, False, rows)
        self.assertEqual(count, 0)  # 本人(user1) ∩ user2 = 空，收窄生效

    def test_non_admin_without_param_sees_own_only(self):
        rows = [
            _pod_row("a", org="ai", username="user1"),
            _pod_row("b", org="ai", username="user2"),
        ]
        count, lst = self._call_query_list({}, False, rows)
        self.assertEqual(count, 1)
        self.assertEqual(lst[0]["pod"], "a")


class TestTotalResourceAggregateApi(unittest.TestCase):

    def test_aggregate_endpoint_returns_rows(self):
        rows = [
            _pod_row("a", org="ai", gpu="2"),
            _pod_row("c", org="other", gpu="1"),
        ]
        with mock.patch("myapp.views.view_total_resource.pod_resource", return_value=rows):
            out = Total_Resource_ModelView_Api().aggregate()
        self.assertEqual(out["status"], 0)
        by_org = {r["resource_group"]: r for r in out["result"]["rows"]}
        self.assertEqual(by_org["ai"]["gpu_req"], 2.0)
        self.assertEqual(by_org["other"]["pod_count"], 1)
        self.assertIn("echart_option", out["result"])


if __name__ == '__main__':
    unittest.main()