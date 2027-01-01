"""数据血缘工具（WP-D / DOC-15）：SQL 表引用解析、OpenLineage 事件构建、Marquez 客户端与图适配。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_blood.py'
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

import requests

from myapp import app, conf, db
from myapp.models.model_dataset import Dataset
from myapp.models.model_dimension import Dimension_table
from myapp.models.model_etl_pipeline import ETL_Pipeline, ETL_Task
from myapp.models.model_job import Pipeline, Task
from myapp.models.model_metadata import Metadata_table
from myapp.models.model_metadata_metric import Metadata_metric
from myapp.models.model_serving import InferenceService
from myapp.models.model_sqllab_query import Sqllab_Query
from myapp.models.model_team import Project
from myapp.models.model_train_model import Training_Model
from myapp.utils import blood
from myapp.utils.blood import (
    BloodBackendError,
    MarquezClient,
    build_events,
    build_node_options,
    emit_lineage_events,
    extract_sql_tables,
    load_static_graph,
    marquez_graph_to_blood,
    parse_node_id,
    prune_blood_graph,
    task_dataset_args,
    task_table_refs,
)

PREFIX = 'bloodwp_test_'


class TestSqlTables(unittest.TestCase):

    def test_select_from_and_join(self):
        reads, writes = extract_sql_tables(
            'select a.x from ods.user_log a join dw.dim_user b on a.uid=b.uid')
        self.assertEqual(reads, ['ods.user_log', 'dw.dim_user'])
        self.assertEqual(writes, [])

    def test_backtick_and_quoted_identifiers(self):
        reads, writes = extract_sql_tables('SELECT * FROM `ods`.`User_Log`')
        self.assertEqual(reads, ['ods.user_log'])
        self.assertEqual(writes, [])

    def test_insert_overwrite_write_target(self):
        reads, writes = extract_sql_tables(
            "INSERT OVERWRITE TABLE dw.result PARTITION(dt='20260101') SELECT * FROM ods.user_log")
        self.assertEqual(reads, ['ods.user_log'])
        self.assertEqual(writes, ['dw.result'])

    def test_create_table_as_select(self):
        reads, writes = extract_sql_tables(
            'CREATE TABLE IF NOT EXISTS dw.result AS SELECT a, b FROM ods.user_log WHERE dt = 1')
        self.assertEqual(writes, ['dw.result'])
        self.assertEqual(reads, ['ods.user_log'])

    def test_cte_name_not_treated_as_table(self):
        reads, writes = extract_sql_tables(
            'WITH tmp AS (SELECT * FROM ods.user_log) SELECT * FROM tmp')
        self.assertEqual(reads, ['ods.user_log'])
        self.assertEqual(writes, [])

    def test_string_literal_and_comments_ignored(self):
        reads, writes = extract_sql_tables(
            "-- from hidden_table\nselect 'from fake_table' as x from ods.real_table /* join fake2 */")
        self.assertEqual(reads, ['ods.real_table'])
        self.assertEqual(writes, [])

    def test_temp_table_not_counted_as_write(self):
        reads, writes = extract_sql_tables('CREATE TEMPORARY TABLE tmp_x AS SELECT * FROM ods.t')
        self.assertEqual(reads, ['ods.t'])
        self.assertEqual(writes, [])

    def test_empty_sql(self):
        self.assertEqual(extract_sql_tables(''), ([], []))
        self.assertEqual(extract_sql_tables(None), ([], []))


class TestTaskArgs(unittest.TestCase):

    def test_task_table_refs_from_sql_and_table_name(self):
        reads, writes = task_table_refs({
            'databaseName': 'dw', 'tableName': 'result',
            'filterSQL': 'select * from ods.user_log where dt=1',
        })
        self.assertIn('ods.user_log', reads)
        self.assertIn('dw.result', writes)

    def test_task_dataset_args(self):
        rows = {'ds_a': mock.Mock(id=11), 'ds_b': mock.Mock(id=22)}
        self.assertEqual(task_dataset_args({'--name': 'ds_a'}, 'dataset', rows), ['ds_a'])
        # --name 仅 dataset 模板视为数据集引用（其他模板同名参数不是数据集）
        self.assertEqual(task_dataset_args({'--name': 'ds_a'}, 'sklearn', rows), [])
        self.assertEqual(task_dataset_args({'--dataset': 'ds_b', '--dataset_id': '11'}, 'sklearn', rows), ['ds_b', 'ds_a'])


class TestEventBuild(unittest.TestCase):
    """在 dev 库插入带前缀的实体行，验证 OpenLineage 事件拓扑，结束后清理。"""

    @classmethod
    def setUpClass(cls):
        cls.project = Project(name=PREFIX + 'proj', describe='blood test', type='org')
        db.session.add(cls.project)
        db.session.commit()
        cls.table = Metadata_table(db='ods', table=PREFIX + 'user_log', describe='t')
        cls.dimension = Dimension_table(table_name=PREFIX + 'dim_user', label='d')
        cls.sqllab = Sqllab_Query(
            qsql='select * from ods.%suser_log' % PREFIX, status='success',
            username='admin', task_id='1', submit_time='2027-01-01 00:00:00',
            start_time='2027-01-01 00:00:00', end_time='2027-01-01 00:00:10',
        )
        cls.dataset = Dataset(name=PREFIX + 'dataset', version='latest', source_type='sqllab')
        db.session.add_all([cls.table, cls.dimension, cls.sqllab, cls.dataset])
        db.session.commit()
        # sqllab 查询结果保存的数据集：路径含 /sqllab/result/<qid>.csv
        cls.dataset.path = '/data/k8s/kubeflow/global/sqllab/result/%s.csv' % cls.sqllab.id
        cls.etl_pipeline = ETL_Pipeline(
            name=PREFIX + 'etl', describe='etl', project_id=cls.project.id, workflow='airflow',
            dag_json='{}', config='{}')
        db.session.add(cls.etl_pipeline)
        db.session.commit()
        cls.etl_task = ETL_Task(
            name=PREFIX + 'etl_task', describe='task', template='hdfs入库至hive',
            etl_task_id='', etl_pipeline_id=cls.etl_pipeline.id,
            task_args=json.dumps({
                'databaseName': 'dw', 'tableName': PREFIX + 'out',
                'filterSQL': 'select * from ods.%suser_log' % PREFIX,
            }))
        cls.metric = Metadata_metric(
            app=PREFIX + 'app', name=PREFIX + 'metric', describe='m',
            caliber='select count(1) from ods.%suser_log' % PREFIX,
            task_id=str('0'))  # 占位，下面对齐到 etl_task.id
        cls.pipeline = Pipeline(
            name=PREFIX + 'pipeline', describe='p', project_id=cls.project.id,
            dag_json='{}', schedule_type='once', cron_time='', image_pull_policy='Always',
            parallelism=1, max_active_runs=3, expired_limit=0, parameter='{}',
            alert_status='Pending,Running,Succeeded,Failed,Terminated', alert_user='')
        db.session.add_all([cls.etl_task, cls.metric])
        db.session.commit()
        cls.metric.task_id = str(cls.etl_task.id)
        db.session.add(cls.pipeline)
        db.session.commit()
        cls.task = Task(
            name=PREFIX + 'task', label='task', pipeline_id=cls.pipeline.id,
            args=json.dumps({'--dataset': PREFIX + 'dataset', '--model_name': PREFIX + 'model'}))
        cls.model = Training_Model(
            name=PREFIX + 'model', version='v1', run_id='run-1', pipeline_id=cls.pipeline.id,
            describe='m', path='', framework='onnx')
        cls.service = InferenceService(
            name=PREFIX + 'svc', label='svc', images='img', model_name=PREFIX + 'model',
            model_version='v1', model_path='', project_id=cls.project.id, namespace='service')
        db.session.add_all([cls.task, cls.model, cls.service])
        db.session.commit()

    @classmethod
    def tearDownClass(cls):
        # 逆外键依赖删除测试数据（只删本用例插入的行）
        for obj in (cls.service, cls.model, cls.task, cls.pipeline, cls.metric, cls.etl_task,
                    cls.etl_pipeline, cls.sqllab, cls.dataset, cls.dimension, cls.table, cls.project):
            db.session.delete(obj)
        db.session.commit()

    def _events(self):
        events = build_events()
        return events

    def test_build_events_openlineage_shape(self):
        events = self._events()
        run_events = [e for e in events if 'eventType' in e]
        self.assertTrue(run_events)
        for e in run_events:
            self.assertIn(e['eventType'], ('START', 'COMPLETE'))
            self.assertTrue(e['producer'])
            self.assertTrue(e['schemaURL'].startswith('https://openlineage.io/spec/2-0-2/'))
            self.assertTrue(e['run']['runId'])
            self.assertIn('job', e)
            self.assertIn('namespace', e['job'])
        for e in [x for x in events if 'eventType' not in x]:
            self.assertEqual(e['schemaURL'].split('#')[-1].lstrip('/'), '$defs/DatasetEvent')
            self.assertIn('namespace', e['dataset'])
            self.assertIn('name', e['dataset'])

    def test_entity_dataset_events_registered(self):
        events = self._events()
        dataset_keys = {(e['dataset']['namespace'], e['dataset']['name'])
                        for e in events if 'dataset' in e}
        self.assertIn((blood.NS_METADATA, 'ods.%suser_log' % PREFIX), dataset_keys)
        self.assertIn((blood.NS_DIMENSION, PREFIX + 'dim_user'), dataset_keys)
        self.assertIn((blood.NS_METRIC, PREFIX + 'metric'), dataset_keys)
        self.assertIn((blood.NS_DATASET, PREFIX + 'dataset'), dataset_keys)
        self.assertIn((blood.NS_MODEL, PREFIX + 'model:v1'), dataset_keys)
        self.assertIn((blood.NS_INFERENCE, PREFIX + 'svc'), dataset_keys)

    def _job_events(self, job_name):
        events = [e for e in self._events()
                  if e.get('job', {}).get('name') == job_name and 'eventType' in e]
        return events

    def test_sqllab_job_reads_table_and_outputs_saved_dataset(self):
        events = self._job_events('sqllab.%s' % self.sqllab.id)
        self.assertEqual({e['eventType'] for e in events}, {'START', 'COMPLETE'})
        complete = [e for e in events if e['eventType'] == 'COMPLETE'][0]
        self.assertEqual(complete['inputs'], [{'namespace': blood.NS_METADATA, 'name': 'ods.%suser_log' % PREFIX}])
        self.assertEqual(complete['outputs'], [{'namespace': blood.NS_DATASET, 'name': PREFIX + 'dataset'}])

    def test_etl_task_parent_pipeline_and_tables_metric(self):
        etl_pipeline_events = self._job_events('etl_pipeline.%s' % self.etl_pipeline.id)
        pipeline_run_id = etl_pipeline_events[0]['run']['runId']
        task_events = self._job_events('etl_task.%s' % self.etl_task.id)
        self.assertEqual(len(task_events), 2)
        parent = task_events[0]['run']['facets']['parent']
        self.assertEqual(parent['job']['name'], 'etl_pipeline.%s' % self.etl_pipeline.id)
        self.assertEqual(parent['run']['runId'], pipeline_run_id)
        complete = [e for e in task_events if e['eventType'] == 'COMPLETE'][0]
        self.assertIn({'namespace': blood.NS_METADATA, 'name': 'ods.%suser_log' % PREFIX}, complete['inputs'])
        self.assertIn({'namespace': blood.NS_METADATA, 'name': 'dw.%sout' % PREFIX}, complete['outputs'])
        self.assertIn({'namespace': blood.NS_METRIC, 'name': PREFIX + 'metric'}, complete['outputs'])

    def test_training_task_parent_dataset_model_and_inference(self):
        pipeline_events = self._job_events('pipeline.%s' % self.pipeline.id)
        pipeline_run_id = pipeline_events[0]['run']['runId']
        task_events = self._job_events('task.%s' % self.task.id)
        parent = task_events[0]['run']['facets']['parent']
        self.assertEqual(parent['job']['name'], 'pipeline.%s' % self.pipeline.id)
        self.assertEqual(parent['run']['runId'], pipeline_run_id)
        complete = [e for e in task_events if e['eventType'] == 'COMPLETE'][0]
        self.assertIn({'namespace': blood.NS_DATASET, 'name': PREFIX + 'dataset'}, complete['inputs'])
        self.assertIn({'namespace': blood.NS_MODEL, 'name': PREFIX + 'model:v1'}, complete['outputs'])
        pipeline_complete = [e for e in pipeline_events if e['eventType'] == 'COMPLETE'][0]
        self.assertIn({'namespace': blood.NS_MODEL, 'name': PREFIX + 'model:v1'}, pipeline_complete['outputs'])

        deploy_events = self._job_events('inference_deploy.%s' % self.service.id)
        deploy_complete = [e for e in deploy_events if e['eventType'] == 'COMPLETE'][0]
        self.assertIn({'namespace': blood.NS_MODEL, 'name': PREFIX + 'model:v1'}, deploy_complete['inputs'])
        self.assertIn({'namespace': blood.NS_INFERENCE, 'name': PREFIX + 'svc'}, deploy_complete['outputs'])

    def test_run_id_stable_across_rebuilds(self):
        first = {e['job']['name']: e['run']['runId'] for e in self._events() if 'eventType' in e and 'job' in e}
        second = {e['job']['name']: e['run']['runId'] for e in self._events() if 'eventType' in e and 'job' in e}
        self.assertEqual(first, second)


class TestEmit(unittest.TestCase):

    def test_emit_posts_events_and_returns_count(self):
        calls = []

        def fake_post(url, json=None, timeout=None):
            calls.append((url, json))
            resp = mock.Mock(status_code=200, text='{}')
            return resp

        with mock.patch('myapp.utils.blood.requests.post', side_effect=fake_post):
            count = emit_lineage_events([{'eventType': 'COMPLETE', 'job': {'name': 'j'}}],
                                        marquez_url='http://marquez:5000', timeout=3)
        self.assertEqual(count, 1)
        self.assertEqual(calls[0][0], 'http://marquez:5000/api/v1/lineage')
        self.assertEqual(calls[0][1]['job']['name'], 'j')

    def test_emit_http_error_raises(self):
        resp = mock.Mock(status_code=500, text='boom')
        with mock.patch('myapp.utils.blood.requests.post', return_value=resp):
            with self.assertRaises(BloodBackendError):
                emit_lineage_events([{'eventType': 'COMPLETE', 'job': {'name': 'j'}}],
                                    marquez_url='http://marquez:5000')

    def test_emit_connection_error_propagates(self):
        with mock.patch('myapp.utils.blood.requests.post', side_effect=requests.ConnectionError('refused')):
            with self.assertRaises(requests.ConnectionError):
                emit_lineage_events([{'eventType': 'COMPLETE', 'job': {'name': 'j'}}],
                                    marquez_url='http://marquez:5000')

    def test_emit_without_marquez_url_raises(self):
        with mock.patch.dict(conf, {'MARQUEZ_URL': ''}):
            with self.assertRaises(BloodBackendError):
                emit_lineage_events([{'eventType': 'COMPLETE', 'job': {'name': 'j'}}])


class TestMarquezClient(unittest.TestCase):

    def setUp(self):
        self.client = MarquezClient(base_url='http://marquez:5000', timeout=2)

    def test_lineage_parses_graph(self):
        payload = {'graph': [
            {'id': 'dataset:cube-studio.metadata:ods.t', 'type': 'DATASET',
             'data': {'name': 'ods.t', 'namespace': 'cube-studio.metadata', 'tags': []},
             'inEdges': [{'origin': 'job:cube-studio:sqllab.1', 'destination': 'dataset:cube-studio.metadata:ods.t'}],
             'outEdges': []},
        ]}
        resp = mock.Mock(status_code=200)
        resp.json.return_value = payload
        with mock.patch('myapp.utils.blood.requests.request', return_value=resp) as req:
            graph = self.client.lineage('dataset:cube-studio.metadata:ods.t', depth=2)
        self.assertEqual(len(graph), 1)
        args, kwargs = req.call_args
        self.assertEqual(args[1], 'http://marquez:5000/api/v1/lineage')
        self.assertEqual(kwargs['params'], {'nodeId': 'dataset:cube-studio.metadata:ods.t', 'depth': 2})

    def test_http_error_raises(self):
        resp = mock.Mock(status_code=503, text='unavailable')
        with mock.patch('myapp.utils.blood.requests.request', return_value=resp):
            with self.assertRaises(BloodBackendError) as ctx:
                self.client.search('%x%')
        self.assertEqual(ctx.exception.status, 503)

    def test_invalid_json_raises(self):
        resp = mock.Mock(status_code=200)
        resp.json.side_effect = ValueError('bad json')
        with mock.patch('myapp.utils.blood.requests.request', return_value=resp):
            with self.assertRaises(BloodBackendError):
                self.client.lineage('job:cube-studio:pipeline.1', depth=1)

    def test_get_dataset_404_returns_none_other_error_raises(self):
        resp404 = mock.Mock(status_code=404, text='not found')
        with mock.patch('myapp.utils.blood.requests.request', return_value=resp404):
            self.assertIsNone(self.client.get_dataset('ns', 'name'))
        resp500 = mock.Mock(status_code=500, text='err')
        with mock.patch('myapp.utils.blood.requests.request', return_value=resp500):
            with self.assertRaises(BloodBackendError):
                self.client.get_dataset('ns', 'name')

    def test_search_returns_results(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {'totalCount': 1, 'results': [
            {'type': 'DATASET', 'name': 'ods.t', 'namespace': 'cube-studio.metadata',
             'nodeId': 'dataset:cube-studio.metadata:ods.t'}]}
        with mock.patch('myapp.utils.blood.requests.request', return_value=resp) as req:
            results = self.client.search('%ods%', limit=5)
        self.assertEqual(results[0]['nodeId'], 'dataset:cube-studio.metadata:ods.t')
        self.assertEqual(req.call_args[1]['params'], {'q': '%ods%', 'limit': 5})

    def test_missing_base_url_raises(self):
        with mock.patch.dict(conf, {'MARQUEZ_URL': ''}):
            with self.assertRaises(BloodBackendError):
                MarquezClient()


class TestGraphAdaptation(unittest.TestCase):

    def _graph(self):
        return [
            {'id': 'dataset:cube-studio.metadata:ods.t', 'type': 'DATASET',
             'data': {'name': 'ods.t', 'namespace': 'cube-studio.metadata', 'tags': ['ods']},
             'inEdges': [],
             'outEdges': [{'origin': 'dataset:cube-studio.metadata:ods.t', 'destination': 'job:cube-studio:etl_task.1'}]},
            {'id': 'job:cube-studio:etl_task.1', 'type': 'JOB', 'data': {'name': 'etl_task.1'},
             'inEdges': [{'origin': 'dataset:cube-studio.metadata:ods.t', 'destination': 'job:cube-studio:etl_task.1'}],
             'outEdges': [{'origin': 'job:cube-studio:etl_task.1', 'destination': 'dataset:cube-studio.dataset:ds1'}]},
            {'id': 'dataset:cube-studio.dataset:ds1', 'type': 'DATASET', 'data': {'name': 'ds1'},
             'inEdges': [{'origin': 'job:cube-studio:etl_task.1', 'destination': 'dataset:cube-studio.dataset:ds1'}],
             'outEdges': [{'origin': 'dataset:cube-studio.dataset:ds1', 'destination': 'job:cube-studio:task.9'}]},
            {'id': 'job:cube-studio:task.9', 'type': 'JOB', 'data': {'name': 'task.9'},
             'inEdges': [{'origin': 'dataset:cube-studio.dataset:ds1', 'destination': 'job:cube-studio:task.9'}],
             'outEdges': [{'origin': 'job:cube-studio:task.9', 'destination': 'dataset:cube-studio.model:m:v1'}]},
            {'id': 'dataset:cube-studio.model:m:v1', 'type': 'DATASET', 'data': {'name': 'm:v1'},
             'inEdges': [{'origin': 'job:cube-studio:task.9', 'destination': 'dataset:cube-studio.model:m:v1'}],
             'outEdges': []},
        ]

    def test_marquez_graph_to_blood_types_and_edges(self):
        nodes = marquez_graph_to_blood(self._graph())
        table = nodes['dataset:cube-studio.metadata:ods.t']
        self.assertEqual(table['node_type'], 'table')
        self.assertEqual(table['platform'], '元数据')
        self.assertEqual(table['node_type_zh'], '库表')
        self.assertEqual(table['upstream'], [])
        self.assertEqual(table['downstream'], ['job:cube-studio:etl_task.1'])
        self.assertIn('ods', table['label'])
        job = nodes['job:cube-studio:etl_task.1']
        self.assertEqual(job['node_type'], 'etl_task')
        self.assertEqual(job['upstream'], ['dataset:cube-studio.metadata:ods.t'])
        self.assertEqual(job['downstream'], ['dataset:cube-studio.dataset:ds1'])
        model = nodes['dataset:cube-studio.model:m:v1']
        self.assertEqual(model['node_type'], 'model')

    def test_prune_asymmetric_depth(self):
        nodes = marquez_graph_to_blood(self._graph())
        focus = 'dataset:cube-studio.dataset:ds1'
        # 上游 1 层（etl_task.1, ods.t 前的 job 节点） + 下游 2 层（task.9, model）
        pruned = prune_blood_graph(nodes, focus, depth_up=1, depth_down=2)
        self.assertEqual(set(pruned), {focus, 'job:cube-studio:etl_task.1', 'job:cube-studio:task.9',
                                       'dataset:cube-studio.model:m:v1'})
        self.assertNotIn('dataset:cube-studio.metadata:ods.t', pruned)
        self.assertEqual(pruned[focus]['upstream'], ['job:cube-studio:etl_task.1'])
        self.assertEqual(pruned[focus]['downstream'], ['job:cube-studio:task.9'])

    def test_prune_zero_depth_keeps_focus_only(self):
        nodes = marquez_graph_to_blood(self._graph())
        pruned = prune_blood_graph(nodes, 'job:cube-studio:etl_task.1', 0, 0)
        self.assertEqual(set(pruned), {'job:cube-studio:etl_task.1'})
        self.assertEqual(pruned['job:cube-studio:etl_task.1']['upstream'], [])
        self.assertEqual(pruned['job:cube-studio:etl_task.1']['downstream'], [])

    def test_parse_node_id(self):
        self.assertEqual(parse_node_id('dataset:ns:ds'), ('dataset', 'ns', 'ds'))
        self.assertEqual(parse_node_id('job:cube-studio:task.1'), ('job', 'cube-studio', 'task.1'))
        self.assertIsNone(parse_node_id('table_ods_user_log'))
        self.assertIsNone(parse_node_id('dataset:ns'))
        self.assertIsNone(parse_node_id(None))

    def test_build_node_options_ordering_and_limit(self):
        nodes = {
            'dataset:ns:user_log': {'node_id': 'dataset:ns:user_log', 'name': 'user_log', 'platform': '元数据',
                                    'node_type': 'table', 'node_type_zh': '库表'},
            'dataset:ns:user_log_v2': {'node_id': 'dataset:ns:user_log_v2', 'name': 'user_log_v2', 'platform': '元数据',
                                       'node_type': 'table', 'node_type_zh': '库表'},
            'dataset:ns:ods_user_log': {'node_id': 'dataset:ns:ods_user_log', 'name': 'ods_user_log', 'platform': '元数据',
                                        'node_type': 'table', 'node_type_zh': '库表'},
        }
        result = build_node_options(nodes, 'user_log', limit=2)
        self.assertEqual([o['name'] for o in result['options'][:2]], ['user_log', 'user_log_v2'])
        self.assertEqual(result['total'], 3)
        self.assertEqual(result['options'][0]['value'], 'dataset:ns:user_log')
        self.assertEqual(result['options'][0]['label'], 'user_log (库表)')
        # 空关键字返回空选项
        self.assertEqual(build_node_options(nodes, '', 10), {'options': [], 'total': 0})
        # limit 越界收敛到 1..100
        self.assertEqual(len(build_node_options(nodes, 'user_log', limit=999)['options']), 3)


class TestStaticGraph(unittest.TestCase):

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _write(self, payload):
        path = os.path.join(self.tmp.name, 'blood.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f)
        return path

    def test_load_static_graph(self):
        path = self._write({
            'node_type_zh': {'table': '库表'},
            'type_style': {'table': {'color': '#111', 'shape': 'rect'}},
            'nodes': {'table_ods_user_log': {'name': 'ods_user_log', 'platform': '元数据',
                                             'node_type': 'table', 'label': ['库表'],
                                             'upstream': [], 'downstream': ['job_1']}},
            'details': {'table_ods_user_log': {'tab1': {'detail': [], 'link': []}}},
        })
        graph = load_static_graph(path)
        self.assertIn('table_ods_user_log', graph['nodes'])
        self.assertEqual(graph['nodes']['table_ods_user_log']['node_type_zh'], '库表')
        self.assertEqual(graph['details']['table_ods_user_log']['tab1']['detail'], [])

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_static_graph(os.path.join(self.tmp.name, 'nope.json'))

    def test_malformed_file_raises(self):
        path = self._write({'details': {}})
        with self.assertRaises(ValueError):
            load_static_graph(path)


if __name__ == '__main__':
    unittest.main()
