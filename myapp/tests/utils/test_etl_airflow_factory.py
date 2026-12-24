import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_max_task_gpu.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

# 工厂纯函数在 install/airflow/dag_spec.py（零 airflow 依赖，测试不装 airflow）
_repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(_repo_root, 'install', 'airflow'))
from dag_spec import build_dag_specs


CONFIGS = [
    {
        'pipeline_id': 1,
        'pipeline_name': 'demo',
        'workflow': 'airflow',
        'dag_json': '{"extract": {"task_id": "11", "upstream": [], "task-config": {"crontab": "1 1 * * *", "selfDepend": "单实例运行", "command": "echo hi"}}, '
                    '"load": {"task_id": "12", "upstream": ["extract"], "task-config": {"command": "echo done"}}}',
        'config': '{}',
    },
]


class TestBuildDagSpecs(unittest.TestCase):
    def test_task_per_dag_with_schedule_and_selfdepend(self):
        specs = build_dag_specs(CONFIGS)
        by_id = {s['dag_id']: s for s in specs}
        self.assertEqual(by_id['cs-demo-extract']['schedule'], '1 1 * * *')
        self.assertEqual(by_id['cs-demo-extract']['max_active_runs'], 1)   # 单实例运行
        self.assertFalse(by_id['cs-demo-extract']['depends_on_past'])
        # 无 crontab 的任务：schedule=None（手动触发/被依赖触发）
        self.assertIsNone(by_id['cs-demo-load']['schedule'])
        self.assertEqual(by_id['cs-demo-load']['max_active_runs'], 16)     # 未声明 selfDepend → 多实例默认
        self.assertEqual(by_id['cs-demo-load']['command'], 'echo done')

    def test_self_depend_variants(self):
        def config_with(self_depend):
            return [{
                'pipeline_id': 1, 'pipeline_name': 'p', 'workflow': 'airflow', 'config': '{}',
                'dag_json': '{"t": {"task_id": "1", "upstream": [], "task-config": {"selfDepend": "%s", "command": "x"}}}' % self_depend,
            }]
        auto = build_dag_specs(config_with('自依赖'))[0]
        self.assertTrue(auto['depends_on_past'])
        single = build_dag_specs(config_with('单实例运行'))[0]
        self.assertEqual(single['max_active_runs'], 1)
        self.assertFalse(single['depends_on_past'])
        multi = build_dag_specs(config_with('多实例运行'))[0]
        self.assertEqual(multi['max_active_runs'], 16)
        self.assertFalse(multi['depends_on_past'])

    def test_upstream_becomes_external_sensor(self):
        specs = build_dag_specs(CONFIGS)
        by_id = {s['dag_id']: s for s in specs}
        sensors = by_id['cs-demo-load']['sensors']
        self.assertEqual(len(sensors), 1)
        self.assertEqual(sensors[0]['external_dag_id'], 'cs-demo-extract')

    def test_task_without_command_is_skipped(self):
        # 无执行体（command）的任务不生成 DAG——不虚构执行（假执行零容忍）
        configs = [{
            'pipeline_id': 1, 'pipeline_name': 'p', 'workflow': 'airflow', 'config': '{}',
            'dag_json': '{"a": {"task_id": "1", "upstream": [], "task-config": {}}, "b": {"task_id": "2", "upstream": [], "task-config": {"command": "x"}}}',
        }]
        specs = build_dag_spec_for_skip(configs)
        self.assertEqual([s['dag_id'] for s in specs], ['cs-p-b'])

    def test_invalid_config_row_skipped(self):
        # 坏行（dag_json 非法）跳过该 pipeline，不炸整批解析
        configs = [dict(CONFIGS[0], dag_json='not-json'), CONFIGS[0]]
        specs = build_dag_specs(configs)
        self.assertEqual(len(specs), 2)


def build_dag_spec_for_skip(configs):
    return build_dag_specs(configs)


if __name__ == '__main__':
    unittest.main()
