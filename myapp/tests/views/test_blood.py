"""数据血缘视图（WP-D / DOC-15）：/blood 三个文档 B 节接口 + /sync 适配层。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_blood.py'
"""
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g

from myapp import app, conf
from myapp.utils.blood import BloodBackendError, NS_DATASET, NS_METADATA, NS_MODEL
from myapp.views.view_blood import Blood

NODE_TABLE = 'dataset:cube-studio.metadata:ods.user_log'
NODE_JOB = 'job:cube-studio:etl_task.1'
NODE_DATASET = 'dataset:cube-studio.dataset:ds1'
NODE_MODEL = 'dataset:cube-studio.model:m:v1'


def _static_payload():
    return {
        'node_type_zh': {'table': '库表', 'sqllab_query': 'SQL查询', 'dataset': '数据集'},
        'type_style': {
            'table': {'color': '#111111', 'shape': 'rect'},
            'sqllab_query': {'color': '#222222', 'shape': 'ellipse'},
            'dataset': {'color': '#333333', 'shape': 'round-rect'},
        },
        'nodes': {
            'table_ods_user_log': {
                'name': 'ods_user_log', 'platform': '元数据', 'node_type': 'table', 'label': ['库表'],
                'upstream': [], 'downstream': ['sqllab_1'],
            },
            'sqllab_1': {
                'name': 'sqllab_1', 'platform': 'SQLLab', 'node_type': 'sqllab_query', 'label': ['SQL查询'],
                'upstream': ['table_ods_user_log'], 'downstream': ['dataset_ds1'],
            },
            'dataset_ds1': {
                'name': 'ds1', 'platform': '数据集', 'node_type': 'dataset', 'label': ['数据集'],
                'upstream': ['sqllab_1'], 'downstream': [],
            },
        },
        'details': {
            'table_ods_user_log': {
                'tab1': {'detail': [{'groupName': '基本信息', 'groupContent': {
                    'label': '基本信息', 'type': 'map', 'value': {'名称': 'ods_user_log'}}}], 'link': []},
            },
        },
    }


def _marquez_graph():
    """Marquez /api/v1/lineage 响应（GraphNode 列表）：table -> etl_task -> ds1 -> task -> model。"""
    return [
        {'id': NODE_TABLE, 'type': 'DATASET',
         'data': {'name': 'ods.user_log', 'namespace': NS_METADATA, 'tags': ['ods']},
         'inEdges': [],
         'outEdges': [{'origin': NODE_TABLE, 'destination': NODE_JOB}]},
        {'id': NODE_JOB, 'type': 'JOB', 'data': {'name': 'etl_task.1'},
         'inEdges': [{'origin': NODE_TABLE, 'destination': NODE_JOB}],
         'outEdges': [{'origin': NODE_JOB, 'destination': NODE_DATASET}]},
        {'id': NODE_DATASET, 'type': 'DATASET', 'data': {'name': 'ds1', 'namespace': NS_DATASET},
         'inEdges': [{'origin': NODE_JOB, 'destination': NODE_DATASET}],
         'outEdges': [{'origin': NODE_DATASET, 'destination': 'job:cube-studio:task.9'}]},
        {'id': 'job:cube-studio:task.9', 'type': 'JOB', 'data': {'name': 'task.9'},
         'inEdges': [{'origin': NODE_DATASET, 'destination': 'job:cube-studio:task.9'}],
         'outEdges': [{'origin': 'job:cube-studio:task.9', 'destination': NODE_MODEL}]},
        {'id': NODE_MODEL, 'type': 'DATASET', 'data': {'name': 'm:v1', 'namespace': NS_MODEL},
         'inEdges': [{'origin': 'job:cube-studio:task.9', 'destination': NODE_MODEL}],
         'outEdges': []},
    ]


class _BloodViewBase(unittest.TestCase):

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _write_static(self, payload=None):
        path = os.path.join(self.tmp.name, 'blood.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload if payload is not None else _static_payload(), f)
        return path

    def _ctx(self, query=''):
        return app.test_request_context('/blood/x' + (('?' + query) if query else ''))


class TestStaticBlood(_BloodViewBase):

    def test_search_node_by_node_id_and_control(self):
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': self._write_static()}):
            with self._ctx('node_id=sqllab_1&depth_up=1&depth_down=1'):
                resp = Blood().search_node()
        self.assertEqual(resp['status'], 0)
        result = resp['result']
        self.assertEqual([n['node_id'] for n in result['blood']],
                         ['dataset_ds1', 'sqllab_1', 'table_ods_user_log'])
        control = result['control']
        self.assertEqual(control['node_ops'], ['detail', 'explore'])
        self.assertEqual(control['direction'], 'horizontal')
        self.assertEqual(control['focus_node_id'], 'sqllab_1')
        self.assertEqual(control['total'], 3)
        self.assertEqual(control['platform_color']['元数据'], '#111111')
        self.assertEqual(control['node_type_zh']['table'], '库表')
        self.assertEqual(control['node_type_zh']['sqllab_query'], 'SQL查询')

    def test_search_node_by_keyword_union_and_depth(self):
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': self._write_static()}):
            with self._ctx('keyword=ds1&depth_up=1&depth_down=0'):
                resp = Blood().search_node()
        result = resp['result']
        self.assertEqual(result['control']['focus_node_id'], 'dataset_ds1')
        self.assertEqual({n['node_id'] for n in result['blood']}, {'dataset_ds1', 'sqllab_1'})

    def test_search_node_falls_back_to_default_focus(self):
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': self._write_static()}):
            with self._ctx('keyword=not-exist-node'):
                resp = Blood().search_node()
        self.assertEqual(resp['result']['control']['focus_node_id'], 'table_ods_user_log')
        self.assertEqual(resp['result']['control']['total'], 3)

    def test_missing_static_file_raises_explicitly(self):
        missing = os.path.join(self.tmp.name, 'missing.json')
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': missing}):
            with self._ctx('node_id=table_ods_user_log'):
                with self.assertRaises(FileNotFoundError):
                    Blood().search_node()

    def test_search_name_ordering_and_limit_clamp(self):
        payload = _static_payload()
        payload['nodes']['dataset_user_log'] = {'name': 'user_log', 'platform': '数据集',
                                                'node_type': 'dataset', 'label': []}
        payload['nodes']['dataset_ods_user_log_v2'] = {'name': 'ods_user_log_v2', 'platform': '数据集',
                                                       'node_type': 'dataset', 'label': []}
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': self._write_static(payload)}):
            with self._ctx('keyword=ods_user_log&limit=2'):
                resp = Blood().search_name()
        result = resp['result']
        self.assertEqual([o['name'] for o in result['options']], ['ods_user_log', 'ods_user_log_v2'])
        self.assertEqual(result['total'], 2)
        option = result['options'][0]
        self.assertEqual(option['value'], 'table_ods_user_log')
        self.assertEqual(option['label'], 'ods_user_log (库表)')
        self.assertEqual(option['node_type_zh'], '库表')
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': self._write_static(payload)}):
            with self._ctx('keyword=ods_user_log&limit=0'):
                resp0 = Blood().search_name()
        self.assertEqual(len(resp0['result']['options']), 1)  # limit 下限钳到 1

    def test_show_existing_and_missing(self):
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': self._write_static()}):
            with self._ctx():
                found = Blood().show('table_ods_user_log')
                missing = Blood().show('no_such_node')
        self.assertEqual(found['status'], 0)
        self.assertEqual(found['result']['tab1']['detail'][0]['groupName'], '基本信息')
        self.assertEqual(found['result']['_meta']['node_id'], 'table_ods_user_log')
        self.assertEqual(found['result']['_meta']['node_type_zh'], '库表')
        self.assertEqual(missing['status'], -1)
        self.assertIn('no_such_node', missing['message'])


class TestLiveBlood(_BloodViewBase):

    def _mock_client(self):
        patcher = mock.patch('myapp.views.view_blood.MarquezClient')
        self.addCleanup(patcher.stop)
        client_cls = patcher.start()
        client = client_cls.return_value
        return client

    def test_search_node_by_node_id(self):
        client = self._mock_client()
        client.lineage.return_value = _marquez_graph()
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('node_id=dataset:cube-studio.dataset:ds1&depth_up=1&depth_down=2'):
                resp = Blood().search_node()
        result = resp['result']
        self.assertEqual(resp['status'], 0)
        control = result['control']
        self.assertEqual(control['focus_node_id'], 'dataset:cube-studio.dataset:ds1')
        self.assertEqual(control['total'], 4)
        by_id = {n['node_id']: n for n in result['blood']}
        self.assertIn(NODE_MODEL, by_id)
        self.assertNotIn(NODE_TABLE, by_id)
        self.assertEqual(by_id[NODE_JOB]['node_type'], 'etl_task')
        self.assertEqual(by_id[NODE_JOB]['platform'], '数据ETL')
        self.assertEqual(result['blood'][0]['node_id'], sorted(by_id)[0])
        self.assertIn('库表', control['node_type_zh'].values())
        self.assertEqual(control['platform_color']['数据ETL'], '#B07AA1')
        client.lineage.assert_called_once_with('dataset:cube-studio.dataset:ds1', 2)

    def test_search_node_by_keyword_unions_subgraphs(self):
        client = self._mock_client()
        client.search.return_value = [
            {'type': 'DATASET', 'name': 'ds1', 'namespace': NS_DATASET, 'nodeId': NODE_DATASET},
            {'type': 'DATASET', 'name': 'm:v1', 'namespace': NS_MODEL, 'nodeId': NODE_MODEL},
        ]
        client.lineage.return_value = _marquez_graph()
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('keyword=cube-studio&depth_up=3&depth_down=3'):
                resp = Blood().search_node()
        result = resp['result']
        self.assertEqual(result['control']['focus_node_id'], NODE_DATASET)
        self.assertEqual(result['control']['total'], 5)
        self.assertEqual(client.lineage.call_count, 2)

    def test_search_node_default_focus_when_not_found(self):
        client = self._mock_client()
        client.lineage.return_value = []
        client.search.side_effect = [
            [],   # keyword 未命中
            [{'type': 'DATASET', 'name': 'table_ods_user_log', 'namespace': NS_METADATA,
              'nodeId': 'dataset:cube-studio.metadata:table_ods_user_log'}],   # 默认焦点查询命中
        ]
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('keyword=nothing-matches'):
                resp = Blood().search_node()
        result = resp['result']
        self.assertEqual(result['control']['focus_node_id'], 'dataset:cube-studio.metadata:table_ods_user_log')
        self.assertEqual(result['control']['total'], 1)
        self.assertEqual(result['blood'][0]['node_type'], 'table')

    def test_lineage_404_treated_as_miss_and_other_error_propagates(self):
        client = self._mock_client()
        client.lineage.side_effect = BloodBackendError('not found', status=404)
        client.search.return_value = []
        client.namespaces.return_value = []
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('node_id=job:cube-studio:nope'):
                resp = Blood().search_node()
        self.assertEqual(resp['status'], 0)
        self.assertEqual(resp['result']['blood'], [])

        client.lineage.side_effect = BloodBackendError('backend 500', status=500)
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('node_id=dataset:cube-studio.dataset:ds1'):
                with self.assertRaises(BloodBackendError):
                    Blood().search_node()

    def test_invalid_depth_returns_status_1(self):
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('depth_up=abc'):
                resp = Blood().search_node()
        self.assertEqual(resp['status'], 1)

    def test_search_name_live(self):
        client = self._mock_client()
        client.search.return_value = [
            {'type': 'DATASET', 'name': 'ods_user_log_v2', 'namespace': NS_METADATA,
             'nodeId': 'dataset:cube-studio.metadata:ods_user_log_v2'},
            {'type': 'DATASET', 'name': 'user_log', 'namespace': NS_METADATA,
             'nodeId': 'dataset:cube-studio.metadata:user_log'},
        ]
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx('q=user_log&limit=1'):
                resp = Blood().search_name()
            with self._ctx('keyword='):
                empty = Blood().search_name()
        self.assertEqual([o['name'] for o in resp['result']['options']], ['user_log'])
        self.assertEqual(resp['result']['total'], 2)
        self.assertEqual(empty['result'], {'options': [], 'total': 0})

    def test_show_dataset_and_job_and_not_found(self):
        client = self._mock_client()
        client.get_dataset.return_value = {
            'name': 'ods.user_log', 'namespace': NS_METADATA, 'type': 'DB_TABLE',
            'physicalName': 'ods.user_log', 'description': 'd', 'sourceName': 'cube-studio',
            'updatedAt': '2027-01-01', 'lastModifiedAt': '2027-01-01',
            'fields': [{'name': 'uid', 'type': 'BIGINT'}], 'tags': ['ods'],
        }
        client.get_job.return_value = {
            'name': 'etl_task.1', 'namespace': 'cube-studio', 'type': 'BATCH', 'description': '',
            'inputs': [{'namespace': NS_METADATA, 'name': 'ods.user_log'}],
            'outputs': [{'namespace': NS_DATASET, 'name': 'ds1'}],
            'latestRun': {'state': 'COMPLETED', 'startedAt': 's', 'endedAt': 'e', 'durationMs': 10},
        }
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx():
                dataset_resp = Blood().show(NODE_TABLE)
                job_resp = Blood().show(NODE_JOB)
        self.assertEqual(dataset_resp['status'], 0)
        self.assertEqual(dataset_resp['result']['_meta']['node_id'], NODE_TABLE)
        self.assertEqual(dataset_resp['result']['_meta']['node_type'], 'table')
        self.assertEqual(dataset_resp['result']['_meta']['label'][0], '库表')
        groups = {item['groupName']: item['groupContent'] for item in dataset_resp['result']['tab1']['detail']}
        self.assertEqual(groups['基本信息']['value']['名称'], 'ods.user_log')
        self.assertEqual(groups['字段']['value'], {'uid': 'BIGINT'})
        self.assertEqual(job_resp['status'], 0)
        self.assertEqual(job_resp['result']['_meta']['node_type'], 'etl_task')
        job_groups = {item['groupName']: item['groupContent'] for item in job_resp['result']['tab1']['detail']}
        self.assertIn('cube-studio.metadata:ods.user_log', job_groups['输入数据集']['value'])

        client.get_dataset.return_value = None
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx():
                missing = Blood().show(NODE_TABLE)
                invalid = Blood().show('not-a-node-id')
        self.assertEqual(missing['status'], -1)
        self.assertEqual(invalid['status'], -1)

    def test_sync_requires_admin_and_reports_event_count(self):
        client = self._mock_client()
        with mock.patch.dict(conf, {'BLOOD_JSON_PATH': ''}):
            with self._ctx():
                g.user = SimpleNamespace(is_admin=lambda: False)
                denied = Blood().sync()
        self.assertEqual(denied['status'], 1)
        with mock.patch('myapp.views.view_blood.blood_util.build_events', return_value=[{'a': 1}, {'b': 2}]), \
             mock.patch('myapp.views.view_blood.blood_util.emit_lineage_events', return_value=2) as emit:
            with self._ctx():
                g.user = SimpleNamespace(is_admin=lambda: True)
                resp = Blood().sync()
        self.assertEqual(resp['status'], 0)
        self.assertEqual(resp['result']['event_count'], 2)
        emit.assert_called_once()


if __name__ == '__main__':
    unittest.main()
