"""ETL 内置引擎契约测试：data_analysis（47 算子模板）与 etl（四组模板）视图。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_etl_data_analysis.py'
"""
import importlib
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.views import view_etl_pipeline_data_analysis as da_view
from myapp.views import view_etl_pipeline_etl as etl_view
from myapp.views.view_etl_pipeline_data_analysis import DATA_ANALYSIS_ETL_PIPELINE
from myapp.views.view_etl_pipeline_etl import ETL_ETL_PIPELINE

EXPECTED_DA_GROUPS = {
    'ingest': 8, 'row_ops': 7, 'col_ops': 7, 'agg_join': 6, 'window_ops': 4,
    'feature': 4, 'ml': 4, 'control': 3, 'platform': 2, 'result': 1, 'custom': 1,
}


def _make_pipeline(pid=3, name='demo', dag_json='{"a": {"template": "csv_read"}}'):
    return SimpleNamespace(
        id=pid, name=name, workflow='data_analysis',
        dag_json=dag_json, config='{"alert": {}}',
    )


def _flatten_templates(all_template):
    result = []
    for group, templates in all_template['templte_list'].items():
        for template in templates:
            result.append((group, template))
    return result


class DataAnalysisTemplateContractTest(unittest.TestCase):
    def setUp(self):
        self.engine = DATA_ANALYSIS_ETL_PIPELINE(_make_pipeline())
        self.all_template = self.engine.all_template

    def test_top_level_contract_fields(self):
        at = self.all_template
        self.assertEqual(at['message'], 'success')
        self.assertEqual(at['status'], 0)
        self.assertIn('templte_list', at)
        self.assertIn('templte_common_ui_config', at)
        self.assertIn('task_metadata_ui_config', at)
        self.assertEqual(at['template_group_order'],
                         ['ingest', 'row_ops', 'col_ops', 'agg_join', 'window_ops',
                          'feature', 'ml', 'control', 'platform', 'result', 'custom'])
        self.assertIn('label', at['task_metadata_ui_config']['metadata'])
        self.assertTrue(at['templte_common_ui_config'])

    def test_templte_list_has_47_operators_and_group_counts(self):
        templates = self.all_template['templte_list']
        self.assertEqual(sorted(templates.keys()), sorted(EXPECTED_DA_GROUPS.keys()))
        total = 0
        for group, count in EXPECTED_DA_GROUPS.items():
            self.assertEqual(len(templates[group]), count, '分组 %s 模板数量不符' % group)
            total += len(templates[group])
        self.assertEqual(total, 47)
        flat = _flatten_templates(self.all_template)
        self.assertEqual(len(flat), 47)
        names = [template['template_name'] for _, template in flat]
        self.assertEqual(len(set(names)), 47)

    def test_template_schema_shape(self):
        for group, template in _flatten_templates(self.all_template):
            self.assertTrue(template.get('template_name'), '模板缺少 template_name')
            self.assertTrue(template.get('label'), '%s 缺少 label' % template.get('template_name'))
            self.assertTrue(template.get('describe'), '%s 缺少 describe' % template.get('template_name'))
            self.assertIn('templte_ui_config', template)
            params = template['templte_ui_config'].get('参数')
            self.assertIsInstance(params, dict)
            self.assertTrue(params, '%s 参数为空' % template['template_name'])
            for param_name, field in params.items():
                for key in ('type', 'label', 'require', 'choice', 'default', 'describe', 'editable'):
                    self.assertIn(key, field, '%s.%s 缺字段 %s' % (template['template_name'], param_name, key))
            self.assertIsInstance(template.get('pass_through'), dict)

    def test_key_operators_have_required_params(self):
        lookup = {t['template_name']: t for _, t in _flatten_templates(self.all_template)}
        self.assertIn('path', lookup['csv_read']['templte_ui_config']['参数'])
        self.assertEqual(lookup['mysql_query']['templte_ui_config']['参数']['sql']['require'], 1)
        self.assertIn('condition', lookup['filter_rows']['templte_ui_config']['参数'])
        self.assertIn('aggregations', lookup['group_aggregate']['templte_ui_config']['参数'])
        self.assertIn('window_size', lookup['window_rolling_mean']['templte_ui_config']['参数'])
        self.assertIn('n_clusters', lookup['kmeans_cluster']['templte_ui_config']['参数'])
        self.assertIn('code', lookup['custom_python']['templte_ui_config']['参数'])

    def test_pipeline_config_ui(self):
        self.assertIsInstance(self.engine.pipeline_config_ui, dict)
        self.assertIn('alert', self.engine.pipeline_config_ui)
        self.assertIn('alert_user', self.engine.pipeline_config_ui['alert'])

    def test_jump_and_run_buttons(self):
        jump = self.engine.pipeline_jump_button()
        self.assertIsInstance(jump, list)
        self.assertTrue(jump)
        for button in jump:
            self.assertEqual(set(button.keys()), {'name', 'action_url', 'icon_svg'})
            self.assertTrue(button['action_url'])
            self.assertTrue(button['icon_svg'].startswith('<svg'))
        run = self.engine.pipeline_run_button()
        self.assertEqual(len(run), 1)
        self.assertEqual(run[0]['name'], '提交')
        self.assertEqual(run[0]['action_url'],
                         '/etl_pipeline_modelview/api/submit_etl_pipeline/3')
        self.assertEqual(set(run[0].keys()), {'name', 'action_url', 'icon_svg'})


class DataAnalysisSubmitDeleteTest(unittest.TestCase):
    def setUp(self):
        self.pipeline = _make_pipeline()
        self.engine = DATA_ANALYSIS_ETL_PIPELINE(self.pipeline)

    def test_submit_pipeline_delegates_to_k8s_tool(self):
        submitted = {'job_name': 'data-analysis-3-abc', 'run_id': 'abc'}
        with mock.patch.object(da_view.k8s_data_analysis, 'submit', return_value=submitted) as m_submit:
            dag_json, redirect_url = self.engine.submit_pipeline()
        self.assertEqual(dag_json, self.pipeline.dag_json)
        self.assertEqual(redirect_url, '')
        m_submit.assert_called_once_with(self.pipeline, pod_type='data-analysis')

    def test_delete_pipeline_delegates_to_k8s_tool(self):
        with mock.patch.object(da_view.k8s_data_analysis, 'delete') as m_delete:
            self.engine.delete_pipeline()
        m_delete.assert_called_once_with(self.pipeline, pod_type='data-analysis')

    def test_k8s_error_propagates(self):
        with mock.patch.object(da_view.k8s_data_analysis, 'submit', side_effect=RuntimeError('k8s down')):
            with self.assertRaisesRegex(RuntimeError, 'k8s down'):
                self.engine.submit_pipeline()
        with mock.patch.object(da_view.k8s_data_analysis, 'delete', side_effect=RuntimeError('k8s down')):
            with self.assertRaisesRegex(RuntimeError, 'k8s down'):
                self.engine.delete_pipeline()


class EtlEngineTemplateTest(unittest.TestCase):
    def setUp(self):
        self.engine = ETL_ETL_PIPELINE(_make_pipeline())
        self.all_template = self.engine.all_template

    def test_four_groups_and_ten_templates(self):
        at = self.all_template
        self.assertEqual(at['message'], 'success')
        self.assertEqual(at['status'], 0)
        self.assertIn('templte_common_ui_config', at)
        self.assertIn('task_metadata_ui_config', at)
        self.assertEqual(len(at['template_group_order']), 4)
        groups = list(at['templte_list'].keys())
        self.assertEqual(len(groups), 4)
        counts = {group: len(templates) for group, templates in at['templte_list'].items()}
        self.assertEqual(sorted(counts.values()), [1, 2, 3, 4])
        flat = _flatten_templates(at)
        self.assertEqual(len(flat), 10)
        names = [template['template_name'] for _, template in flat]
        for expected in ('已存在任务', 'xx平台任务流', 'hdfs入库至hive', 'hive出库至hdfs',
                         'hdfs导入cos', 'cos导入hdfs', 'SparkScala', 'SQL', 'pyspark', 'shell'):
            self.assertIn(expected, names)

    def test_etl_template_param_schema(self):
        lookup = {t['template_name']: t for _, t in _flatten_templates(self.all_template)}
        hdfs_in = lookup['hdfs入库至hive']['templte_ui_config']['参数']
        for required in ('charSet', 'databaseName', 'tableName', 'delimiter', 'failedOnZeroWrited',
                         'partitionType', 'sourceFilePath', 'sourceFileNames',
                         'sourceColumnNames', 'targetColumnNames', 'loadMode'):
            self.assertIn(required, hdfs_in)
        self.assertIn('filterSQL', lookup['hive出库至hdfs']['templte_ui_config']['参数'])
        self.assertIn('jar_path', lookup['SparkScala']['templte_ui_config']['参数'])
        self.assertIn('className', lookup['SparkScala']['templte_ui_config']['参数'])
        self.assertIn('py_script_path', lookup['pyspark']['templte_ui_config']['参数'])
        self.assertIn('command', lookup['shell']['templte_ui_config']['参数'])

    def test_pipeline_config_and_buttons(self):
        self.assertIn('alert', self.engine.pipeline_config_ui)
        jump = self.engine.pipeline_jump_button()
        self.assertTrue(jump)
        run = self.engine.pipeline_run_button()
        self.assertEqual(run[0]['name'], '提交')
        self.assertIn('/3', run[0]['action_url'])

    def test_submit_and_delete_delegate_to_k8s_tool(self):
        pipeline = _make_pipeline()
        engine = ETL_ETL_PIPELINE(pipeline)
        with mock.patch.object(etl_view.k8s_data_analysis, 'submit',
                               return_value={'job_name': 'x'}) as m_submit:
            dag_json, redirect_url = engine.submit_pipeline()
        self.assertEqual(dag_json, pipeline.dag_json)
        self.assertEqual(redirect_url, '')
        m_submit.assert_called_once_with(
            pipeline, pod_type='etl',
            command=['python', '/app/etl_runner.py', '/etc/dag/dag.json'])
        with mock.patch.object(etl_view.k8s_data_analysis, 'delete') as m_delete:
            engine.delete_pipeline()
        m_delete.assert_called_once_with(pipeline, pod_type='etl')


class WorkflowDispatchTest(unittest.TestCase):
    """引擎动态加载约定：模块名 view_etl_pipeline_<workflow>，类名 <WORKFLOW>_ETL_PIPELINE。"""

    def test_engine_classes_follow_naming_convention(self):
        for workflow, cls_name in (('data_analysis', 'DATA_ANALYSIS_ETL_PIPELINE'),
                                   ('etl', 'ETL_ETL_PIPELINE')):
            module = importlib.import_module('myapp.views.view_etl_pipeline_' + workflow)
            engine_cls = getattr(module, workflow.upper() + '_ETL_PIPELINE')
            self.assertIs(engine_cls, {'data_analysis': DATA_ANALYSIS_ETL_PIPELINE,
                                       'etl': ETL_ETL_PIPELINE}[workflow])
            self.assertEqual(cls_name, workflow.upper() + '_ETL_PIPELINE')

    def test_unknown_workflow_raises_module_not_found(self):
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module('myapp.views.view_etl_pipeline_unknown_engine')


if __name__ == '__main__':
    unittest.main()
