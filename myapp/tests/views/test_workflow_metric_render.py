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
