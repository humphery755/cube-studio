import os
import sys
import unittest
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_chat_prompt.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app
from myapp.views.view_pipeline import make_workflow_yaml, PRIORITY_MAP, \
    Pipeline_ModelView_Base, Pipeline_ModelView_Api


def _pipeline(priority):
    return SimpleNamespace(name='p-test', describe='d',
                           project=SimpleNamespace(pipeline_namespace='ns'),
                           parallelism=1, priority=priority)


class TestPipelinePriority(unittest.TestCase):
    def test_priority_map(self):
        self.assertEqual(PRIORITY_MAP, {'high': 100, 'low': 10})

    def test_crd_high_low(self):
        with app.app_context():
            for p, want in (('high', 100), ('low', 10)):
                crd = make_workflow_yaml(_pipeline(p), {}, [], [], [])
                self.assertEqual(crd['spec']['priority'], want)

    def test_crd_invalid_fails_fast(self):
        with app.app_context():
            with self.assertRaises(KeyError):
                make_workflow_yaml(_pipeline('mid'), {}, [], [], [])

    def test_edit_columns(self):
        self.assertIn('priority', Pipeline_ModelView_Base.edit_columns)
        self.assertIn('priority', Pipeline_ModelView_Api.edit_columns)


if __name__ == '__main__':
    unittest.main()
