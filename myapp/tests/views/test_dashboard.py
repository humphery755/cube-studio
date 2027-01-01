"""数据大屏（WP-D / DOC-27）：py_dashboard 范围裁剪/RLS/Superset 客户端 + view_dashboard + bootstrap 脚本。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_dashboard.py'
"""
import importlib.util
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g

from myapp import app, conf
from myapp.utils.py import py_dashboard
from myapp.utils.py.py_dashboard import DashboardBackendError, SupersetClient, build_rls_rules, build_scope, get_widget
from myapp.views.view_dashboard import Dashboard

BOOTSTRAP_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    'install', 'kubernetes', 'superset', 'bootstrap_dashboard.py')


def load_bootstrap():
    spec = importlib.util.spec_from_file_location('bootstrap_dashboard', BOOTSTRAP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestScopeAndRls(unittest.TestCase):

    def test_admin_scope_has_no_rls(self):
        admin = SimpleNamespace(username='admin', is_admin=lambda: True)
        scope = build_scope(admin)
        self.assertTrue(scope['is_admin'])
        self.assertIsNone(scope['project_ids'])
        self.assertEqual(build_rls_rules(scope, get_widget('workflow_stats')), [])

    def test_user_scope_uses_joined_projects(self):
        user = SimpleNamespace(username='alice', is_admin=lambda: False)
        with mock.patch('myapp.security_manager.get_join_projects_id', return_value=[3, 1]) as get_ids:
            scope = build_scope(user)
        self.assertEqual(scope, {'is_admin': False, 'username': 'alice', 'project_ids': [1, 3]})
        get_ids.assert_called_once()

    def test_rls_clause_user_scoped_dataset(self):
        scope = {'is_admin': False, 'username': "o'neil", 'project_ids': [1]}
        rules = build_rls_rules(scope, get_widget('workflow_stats'), dataset_ids={})
        self.assertEqual(rules, [{'clause': "username = 'o''neil'"}])
        rules_sql = build_rls_rules(scope, get_widget('sqllab_stats'), dataset_ids={})
        self.assertEqual(rules_sql, [{'clause': "username = 'o''neil'"}])

    def test_rls_clause_project_scoped_dataset(self):
        scope = {'is_admin': False, 'username': 'alice', 'project_ids': [2, 5]}
        rules = build_rls_rules(scope, get_widget('model_stats'), dataset_ids={})
        self.assertEqual(rules, [{'clause': 'project_id IN (2,5)'}])
        empty_scope = {'is_admin': False, 'username': 'alice', 'project_ids': []}
        rules_empty = build_rls_rules(empty_scope, get_widget('model_stats'), dataset_ids={})
        self.assertEqual(rules_empty, [{'clause': '1 = 0'}])

    def test_rls_clause_dataset_owner(self):
        scope = {'is_admin': False, 'username': 'alice', 'project_ids': []}
        rules = build_rls_rules(scope, get_widget('dataset_stats'), dataset_ids={})
        self.assertEqual(rules, [{'clause': "(owner LIKE '%alice%' OR owner LIKE '%*%')"}])

    def test_rls_rules_with_dataset_id_scope(self):
        scope = {'is_admin': False, 'username': 'alice', 'project_ids': [7]}
        rules = build_rls_rules(scope, get_widget('inference_stats'), dataset_ids={'inferenceservice': 12})
        self.assertEqual(rules, [{'dataset': 12, 'clause': 'project_id IN (7)'}])

    def test_unknown_dataset_refuses_token(self):
        scope = {'is_admin': False, 'username': 'alice', 'project_ids': []}
        with self.assertRaises(DashboardBackendError):
            py_dashboard._rls_clause('unknown_table', scope)


class TestSupersetClient(unittest.TestCase):

    def test_login_and_guest_token_request_contract(self):
        calls = []

        def fake_post(url, json=None, headers=None, timeout=None):
            calls.append((url, json, headers))
            resp = mock.Mock(status_code=200)
            if url.endswith('/security/login'):
                resp.json.return_value = {'access_token': 'access-token'}
            else:
                resp.json.return_value = {'token': 'guest-token'}
            return resp

        with mock.patch('myapp.utils.py.py_dashboard.requests.post', side_effect=fake_post):
            client = SupersetClient(base_url='http://superset:8088/', username='svc', password='pwd', timeout=5)
            token = client.guest_token(
                resources=[{'type': 'dashboard', 'id': 'uuid-1'}],
                rls=[{'dataset': 3, 'clause': "username = 'alice'"}],
                user_info={'username': 'alice', 'first_name': 'alice', 'last_name': ''},
            )
        self.assertEqual(token, 'guest-token')
        self.assertEqual(calls[0][0], 'http://superset:8088/api/v1/security/login')
        self.assertEqual(calls[0][1]['provider'], 'db')
        self.assertEqual(calls[1][0], 'http://superset:8088/api/v1/security/guest_token/')
        self.assertEqual(calls[1][2]['Authorization'], 'Bearer access-token')
        self.assertEqual(calls[1][1]['resources'], [{'type': 'dashboard', 'id': 'uuid-1'}])
        # guest token 的 rls 必传（即使为空列表）
        self.assertEqual(calls[1][1]['rls'], [{'dataset': 3, 'clause': "username = 'alice'"}])

    def test_http_error_raises(self):
        resp = mock.Mock(status_code=403, text='denied')
        with mock.patch('myapp.utils.py.py_dashboard.requests.post', return_value=resp):
            client = SupersetClient(base_url='http://superset:8088', username='svc', password='pwd')
            with self.assertRaises(DashboardBackendError) as ctx:
                client.login()
        self.assertEqual(ctx.exception.status, 403)

    def test_missing_token_raises(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {}
        with mock.patch('myapp.utils.py.py_dashboard.requests.post', return_value=resp):
            client = SupersetClient(base_url='http://superset:8088', username='svc', password='pwd')
            with self.assertRaises(DashboardBackendError):
                client.login()

    def test_missing_url_raises(self):
        with mock.patch.dict(conf, {'SUPERSET_URL': ''}):
            with self.assertRaises(DashboardBackendError):
                SupersetClient()


class TestLayoutAndWidget(unittest.TestCase):

    def _admin(self):
        return SimpleNamespace(username='admin', is_admin=lambda: True)

    def test_layout_structure_and_row_packing(self):
        result = py_dashboard.layout_payload(self._admin())
        self.assertIn('title', result)
        self.assertIn('subtitle', result)
        self.assertTrue(result['scope']['is_admin'])
        groups = {g['name']: g for g in result['groups']}
        self.assertEqual(set(groups), {'任务运营', '资产与服务'})
        urls = []
        for group in result['groups']:
            for row in group['rows']:
                widths = sum(col['ratio']['width'] for col in row['columns'])
                self.assertLessEqual(widths, 1.0001)
                self.assertGreater(row['height'], 0)
                for col in row['columns']:
                    urls.append(col['url'])
                    self.assertEqual(col['url'], '/dashboard/api/widget/%s' % col['widget_id'])
                    self.assertEqual(set(col['ratio']), {'width', 'height'})
        self.assertEqual(sorted(urls), sorted('/dashboard/api/widget/%s' % w['widget_id'] for w in py_dashboard.WIDGETS))

    def test_widget_payload_unknown_or_unconfigured_raises(self):
        with self.assertRaises(DashboardBackendError):
            py_dashboard.widget_payload('nope', self._admin())
        with mock.patch.dict(conf, {'SUPERSET_DASHBOARDS': {}}):
            with self.assertRaises(DashboardBackendError):
                py_dashboard.widget_payload('workflow_stats', self._admin())

    def test_widget_payload_signs_guest_token_with_rls(self):
        user = SimpleNamespace(username='alice', is_admin=lambda: False)
        with mock.patch.dict(conf, {'SUPERSET_DASHBOARDS': {'workflow_stats': 'uuid-wf'},
                                    'SUPERSET_DATASET_IDS': {'workflow': 4}}), \
             mock.patch('myapp.security_manager.get_join_projects_id', return_value=[1]), \
             mock.patch('myapp.utils.py.py_dashboard.SupersetClient') as client_cls:
            client = client_cls.return_value
            client.base_url = 'http://superset:8088'
            client.guest_token.return_value = 'guest-token'
            result = py_dashboard.widget_payload('workflow_stats', user)
        self.assertEqual(result['widget_id'], 'workflow_stats')
        self.assertEqual(result['type'], 'superset')
        self.assertEqual(result['superset_domain'], 'http://superset:8088')
        self.assertEqual(result['dashboard_uuid'], 'uuid-wf')
        self.assertEqual(result['guest_token'], 'guest-token')
        self.assertTrue(result['ui_config']['hideTab'])
        self.assertEqual(result['rls_count'], 1)
        kwargs = client.guest_token.call_args[1]
        self.assertEqual(kwargs['resources'], [{'type': 'dashboard', 'id': 'uuid-wf'}])
        self.assertEqual(kwargs['rls'], [{'dataset': 4, 'clause': "username = 'alice'"}])
        self.assertEqual(kwargs['user_info']['username'], 'alice')

    def test_view_endpoints(self):
        user = self._admin()
        with app.test_request_context('/dashboard/api/layout'):
            g.user = user
            resp = Dashboard().layout()
        self.assertEqual(resp['status'], 0)
        self.assertEqual(resp['result']['title'], conf.get('DASHBOARD_TITLE', '数据大屏'))

        with mock.patch.dict(conf, {'SUPERSET_DASHBOARDS': {'workflow_stats': 'uuid-wf'}}), \
             mock.patch('myapp.utils.py.py_dashboard.SupersetClient') as client_cls:
            client_cls.return_value.base_url = 'http://superset:8088'
            client_cls.return_value.guest_token.return_value = 'guest-token'
            with app.test_request_context('/dashboard/api/widget/workflow_stats'):
                g.user = user
                widget_resp = Dashboard().widget('workflow_stats')
        self.assertEqual(widget_resp['status'], 0)
        self.assertEqual(widget_resp['result']['dashboard_uuid'], 'uuid-wf')

        with mock.patch.dict(conf, {'SUPERSET_DASHBOARDS': {}}):
            with app.test_request_context('/dashboard/api/widget/workflow_stats'):
                g.user = user
                with self.assertRaises(DashboardBackendError):
                    Dashboard().widget('workflow_stats')


class TestBootstrapScript(unittest.TestCase):

    def setUp(self):
        self.mod = load_bootstrap()

    def test_widget_defs_align_with_platform_catalogue(self):
        self.assertEqual(set(self.mod.WIDGET_DEFS), {w['widget_id'] for w in py_dashboard.WIDGETS})
        for widget in py_dashboard.WIDGETS:
            self.assertEqual(self.mod.WIDGET_DEFS[widget['widget_id']]['table'], widget['dataset'])

    def test_build_chart_params_and_position(self):
        params = self.mod.build_chart_params(7, {'viz_type': 'table', 'groupby': ['status'], 'metrics': ['count']})
        self.assertEqual(params['datasource'], '7__table')
        self.assertEqual(params['groupby'], ['status'])
        self.assertTrue(params['order_desc'])
        big = self.mod.build_chart_params(7, {'viz_type': 'big_number_total', 'metric': 'count'})
        self.assertEqual(big['metric'], 'count')
        position = json.loads(self.mod.build_position_json([11, 12]))
        self.assertEqual(position['DASHBOARD_VERSION_KEY'], 'v2')
        self.assertEqual(position['GRID_ID']['children'], ['ROW-0', 'ROW-1'])
        self.assertEqual(position['CHART-11']['meta']['chartId'], 11)
        self.assertEqual(position['ROW-0']['children'], ['CHART-11'])

    def test_provision_creates_all_assets(self):
        class FakeApi:
            def __init__(self):
                self.calls = []
                self.next_id = 100
                self.existing = {'/api/v1/database/': [], '/api/v1/dataset/': [],
                                 '/api/v1/dashboard/': [], '/api/v1/chart/': []}

            def request(self, method, path, params=None, payload=None, auth=True):
                self.calls.append((method, path, payload))
                if method == 'GET':
                    return {'result': self.existing[path]}
                if path.endswith('/embedded'):
                    return {'result': {'uuid': 'emb-%s' % path.split('/')[-2]}}
                self.next_id += 1
                if method == 'POST' and path in self.existing:
                    item = dict(payload or {})
                    item['id'] = self.next_id
                    if path == '/api/v1/dataset/':
                        item['database'] = {'id': payload['database']}
                    self.existing[path].append(item)
                    return {'id': self.next_id}
                if method == 'POST':
                    item = dict(payload or {})
                    item['id'] = self.next_id
                    if path == '/api/v1/chart/':
                        self.existing['/api/v1/chart/'].append(item)
                    elif path == '/api/v1/dashboard/':
                        self.existing['/api/v1/dashboard/'].append(item)
                    elif path == '/api/v1/dataset/':
                        self.existing['/api/v1/dataset/'].append(item)
                    return {'id': self.next_id}
                return {}

        api = FakeApi()
        result = self.mod.provision(api, 'cube-studio', 'mysql+pymysql://ro:pw@db:3306/cs', ['https://platform.local'])
        self.assertEqual(set(result['widgets']), set(self.mod.WIDGET_DEFS))
        self.assertIn('workflow', result['datasets'])
        self.assertTrue(all(v.startswith('emb-') for v in result['widgets'].values()))
        post_paths = [c[1] for c in api.calls if c[0] == 'POST']
        embedded_calls = [p for p in post_paths if p.endswith('/embedded')]
        self.assertEqual(len(embedded_calls), len(self.mod.WIDGET_DEFS))
        chart_posts = [c for c in api.calls if c[0] == 'POST' and c[1] == '/api/v1/chart/']
        self.assertTrue(chart_posts)
        self.assertEqual(json.loads(chart_posts[0][2]['params'])['viz_type'], chart_posts[0][2]['viz_type'])
        # 幂等：第二次运行不重复 POST 资产（仅 PUT 更新）
        api.calls.clear()
        second = self.mod.provision(api, 'cube-studio', 'mysql+pymysql://ro:pw@db:3306/cs', ['https://platform.local'])
        self.assertEqual(second, result)
        post_paths_second = [c[1] for c in api.calls if c[0] == 'POST']
        self.assertFalse([p for p in post_paths_second if p in ('/api/v1/database/', '/api/v1/dataset/',
                                                                '/api/v1/dashboard/', '/api/v1/chart/')])

    def test_embedded_missing_uuid_raises(self):
        class BadApi:
            def request(self, method, path, params=None, payload=None, auth=True):
                return {'result': {}}
        with self.assertRaises(RuntimeError):
            self.mod.ensure_embedded(BadApi(), 1, ['https://x'])


if __name__ == '__main__':
    unittest.main()
