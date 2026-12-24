"""S7/S4 pipeline 产出端测试：task.outputs→Argo artifacts 接线与 HostNetwork 端口分配。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_pipeline_outputs_ports.py'
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.views.view_pipeline import build_output_artifacts


class BuildOutputArtifactsTest(unittest.TestCase):
    """task.outputs 声明 → Argo outputs.artifacts；非法声明快速失败。"""

    def test_declared_outputs_become_artifacts(self):
        arts = build_output_artifacts('{"metric": "/metric.json"}', 'demo-task')
        self.assertEqual(arts, [{'name': 'metric', 'path': '/metric.json'}])

    def test_empty_outputs_yield_no_artifacts(self):
        self.assertEqual(build_output_artifacts('', 'demo-task'), [])
        self.assertEqual(build_output_artifacts(None, 'demo-task'), [])
        self.assertEqual(build_output_artifacts('{}', 'demo-task'), [])

    def test_non_dict_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('[1,2]', 'demo-task')

    def test_non_str_path_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('{"m": 123}', 'demo-task')

    def test_empty_path_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('{"m": ""}', 'demo-task')

    def test_invalid_json_rejected(self):
        with self.assertRaisesRegex(ValueError, 'demo-task'):
            build_output_artifacts('not-json', 'demo-task')


if __name__ == '__main__':
    unittest.main()
