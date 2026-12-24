"""S7 渲染端测试：节点详情 metric_content → echart 渲染项三分支。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_workflow_metric_render.py'
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.views.view_workflow import metric_render_items
from myapp.views.view_workflow import node_port_url


class NodePortUrlTest(unittest.TestCase):
    """S4 节点访问入口：hostIP + 首个 hostPort；未调度/未开端口显式文案不造假 URL。"""

    def test_url_composed_from_host_ip_and_port(self):
        ports = [{'containerPort': 41234, 'hostPort': 41234}, {'containerPort': 41235, 'hostPort': 41235}]
        self.assertEqual(node_port_url('10.0.0.5', ports), 'http://10.0.0.5:41234')

    def test_no_ports_means_disabled(self):
        self.assertEqual(node_port_url('10.0.0.5', []), '未开启端口')

    def test_no_host_ip_means_unscheduled(self):
        self.assertEqual(node_port_url('', [{'hostPort': 41234}]), '未调度')
        self.assertEqual(node_port_url(None, [{'hostPort': 41234}]), '未调度')


class MetricRenderItemsTest(unittest.TestCase):
    def test_valid_json_yields_echart_item_with_raw_content(self):
        option = '{"xAxis": {"type": "category"}, "series": [{"type": "line", "data": [1, 2]}]}'
        items = metric_render_items(option, 'mlpipeline/wf/node/metric')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['groupName'], '任务结果')
        self.assertEqual(items[0]['groupContent']['type'], 'echart')
        self.assertEqual(items[0]['groupContent']['value'], option)

    def test_invalid_json_yields_explicit_error_item(self):
        items = metric_render_items('not-json{', 'mlpipeline/wf/node/metric')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['groupContent']['type'], 'text')
        self.assertIn('解析', items[0]['groupContent']['value'])
        self.assertIn('mlpipeline/wf/node/metric', items[0]['groupContent']['value'])

    def test_empty_content_yields_no_items(self):
        self.assertEqual(metric_render_items('', 'k'), [])
        self.assertEqual(metric_render_items(None, 'k'), [])


if __name__ == '__main__':
    unittest.main()
