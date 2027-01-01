"""runner 冒烟：拓扑执行、预览/进度/日志落盘、未知算子显式报错退出码 1、循环依赖检测。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app')
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import runner  # noqa: E402
from ctx import Context  # noqa: E402

SEED_CODE = (
    "import pandas as pd\n"
    "result = pd.DataFrame({'a': [1, 2, 3], 'b': ['x', 'y', 'z']})\n"
)


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _write_dag(self, dag):
        dag_path = os.path.join(self.tmp.name, 'dag.json')
        with open(dag_path, 'w', encoding='utf-8') as handle:
            json.dump(dag, handle, ensure_ascii=False)
        return dag_path

    def _dag(self):
        return {
            'seed': {
                'task_id': '1', 'template': 'custom_python', 'upstream': [],
                'task-config': {'code': SEED_CODE},
            },
            'filter': {
                'task_id': '2', 'template': 'filter_rows', 'upstream': ['seed'],
                'task-config': {'condition': 'a > 1'},
            },
            'alert': {
                'task_id': '3', 'template': 'result_alert', 'upstream': ['filter'],
                'task-config': {'message': 'done ${RUN_ID}', 'level': 'info'},
            },
        }

    def test_topological_order(self):
        order = runner.topological_order(self._dag())
        self.assertEqual(order, ['seed', 'filter', 'alert'])

    def test_cycle_and_missing_upstream_detected(self):
        with self.assertRaisesRegex(ValueError, '循环依赖'):
            runner.topological_order({
                'a': {'upstream': ['b']}, 'b': {'upstream': ['a']},
            })
        with self.assertRaisesRegex(ValueError, '上游不存在'):
            runner.topological_order({'a': {'upstream': ['missing']}})

    def test_run_dag_writes_preview_progress_logs(self):
        tmp_root = os.path.join(self.tmp.name, 'results')
        ctx = Context(pipeline_id='7', pipeline_name='demo', run_id='r1',
                      creator='admin', now_ts='2027-01-01 08:00:00', results_root=tmp_root)
        results = runner.run_dag(self._dag(), ctx)
        self.assertEqual(len(results['filter']), 2)
        base = os.path.join(tmp_root, '7', 'r1')
        for task_id in ('1', '2', '3'):
            self.assertTrue(os.path.exists(os.path.join(base, task_id, 'preview.json')))
            self.assertTrue(os.path.exists(os.path.join(base, task_id, 'node.log')))
        with open(os.path.join(base, '1', 'preview.json'), encoding='utf-8') as handle:
            preview_data = json.load(handle)
        self.assertEqual(preview_data['type'], 'dataframe')
        self.assertEqual(preview_data['shape'], [3, 2])
        with open(os.path.join(base, 'progress.json'), encoding='utf-8') as handle:
            progress = json.load(handle)
        self.assertEqual(progress['statuses'], {'seed': 'success', 'filter': 'success', 'alert': 'success'})
        with open(os.path.join(base, 'alerts.jsonl'), encoding='utf-8') as handle:
            alert = json.loads(handle.readline())
        self.assertIn('done', alert['message'])

    def test_main_success_and_variable_render(self):
        dag_path = self._write_dag(self._dag())
        env = {
            'PIPELINE_ID': '8', 'PIPELINE_NAME': 'demo', 'RUN_ID': 'r2',
            'CREATOR': 'alice', 'PROJECT_NAME': 'proj',
            'NOW_TS': '2027-01-01 08:00:00', 'PIPELINE_RESULTS_ROOT': self.tmp.name,
        }
        with mock.patch.dict(os.environ, env):
            code = runner.main([dag_path])
        self.assertEqual(code, 0)
        base = os.path.join(self.tmp.name, '8', 'r2')
        self.assertTrue(os.path.exists(os.path.join(base, '1', 'preview.json')))

    def test_main_unknown_operator_returns_1(self):
        dag = {'bad': {'task_id': '9', 'template': 'not_registered', 'upstream': [], 'task-config': {}}}
        dag_path = self._write_dag(dag)
        env = {
            'PIPELINE_ID': '9', 'RUN_ID': 'r3',
            'NOW_TS': '2027-01-01 08:00:00', 'PIPELINE_RESULTS_ROOT': self.tmp.name,
        }
        with mock.patch.dict(os.environ, env):
            code = runner.main([dag_path])
        self.assertEqual(code, 1)
        log_path = os.path.join(self.tmp.name, '9', 'r3', '9', 'node.log')
        with open(log_path, encoding='utf-8') as handle:
            log_text = handle.read()
        self.assertIn('未知算子: not_registered', log_text)

    def test_context_render_date_variables(self):
        ctx = Context(pipeline_id='1', run_id='r1', now_ts='2027-01-01 08:00:00',
                      results_root=self.tmp.name)
        rendered = ctx.render({'path': '/data/${YYYYMMDD}/${YYYYMM}/${RUN_ID}.csv',
                               'nested': ['${PIPELINE_ID}']})
        self.assertEqual(rendered['path'], '/data/20270101/202701/r1.csv')
        self.assertEqual(rendered['nested'], ['1'])


if __name__ == '__main__':
    unittest.main()
