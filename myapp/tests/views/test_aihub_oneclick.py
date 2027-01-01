"""AIHub 一键操作端点：/model_market/<category>/api/{notebook,train,service,service/delete,web,register}。

登录用户可达（应用全局 check_login 门禁）；部署/一键操作的项目组权限由 aihub_actions 校验。
本测试走视图方法（mock aihub_actions 与 DB 查询），校验路由注册、302 跳转目标与错误码。
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from werkzeug.exceptions import HTTPException

from myapp import app, appbuilder, conf
from myapp.utils import aihub_actions
from myapp.views import view_aihub  # 导入即注册 6 个分类市场 API

CATEGORIES = ('visual', 'voice', 'language', 'multimodal', 'aigc', 'all')


class _FakeUser:
    def __init__(self):
        self.id = 1
        self.username = 'admin'

    def is_admin(self):
        return True


class AihubOneClickViewTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.view = next(v for v in appbuilder.baseviews
                        if getattr(v, 'route_base', '') == '/model_market/all/api')

    def _ctx(self, path):
        ctx = app.test_request_context(path)
        ctx.push()
        self.addCleanup(ctx.pop)
        g.user = _FakeUser()

    def test_routes_registered_for_every_market_category(self):
        rules = {r.rule for r in app.url_map.iter_rules()}
        for category in CATEGORIES:
            base = '/model_market/%s/api' % category
            for path in ('/notebook/<int:aihub_id>', '/train/<int:aihub_id>', '/service/<int:aihub_id>',
                         '/service/delete/<int:aihub_id>', '/web/<int:aihub_id>', '/register'):
                self.assertIn(base + path, rules, base + path)

    def test_notebook_redirects_to_notebook_list(self):
        aihub = type('A', (), {'id': 1, 'name': 'app1'})()
        notebook = type('N', (), {'name': 'aihub-app1'})()
        self._ctx('/model_market/all/api/notebook/1')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'create_notebook', return_value=notebook) as create:
            resp = self.view.aihub_notebook(1)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers['Location'], conf.get('MODEL_URLS', {}).get('notebook', '/'))
        self.assertEqual(create.call_args[0][0], aihub)

    def test_train_redirects_to_pipeline_editor(self):
        aihub = type('A', (), {'id': 2, 'name': 'app1'})()
        pipeline = type('P', (), {'id': 9})()
        self._ctx('/model_market/all/api/train/2')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'create_train_pipeline', return_value=pipeline):
            resp = self.view.aihub_train(2)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers['Location'], '/pipeline_modelview/api/web/9')

    def test_service_redirects_to_pod_search(self):
        aihub = type('A', (), {'id': 3, 'name': 'app1'})()
        self._ctx('/model_market/all/api/service/3')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'deploy_web', return_value={'host': 'app1.service.local.com'}) as deploy, \
                mock.patch.object(aihub_actions, 'pod_search_url', return_value='/k8s/web/search/dev/aihub/app1'):
            resp = self.view.aihub_service(3)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers['Location'], '/k8s/web/search/dev/aihub/app1')
        deploy.assert_called_once()

    def test_service_delete_redirects_to_pod_search(self):
        aihub = type('A', (), {'id': 4, 'name': 'app1'})()
        self._ctx('/model_market/all/api/service/delete/4')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'uninstall_web', return_value={}) as uninstall, \
                mock.patch.object(aihub_actions, 'pod_search_url', return_value='/k8s/web/search/dev/aihub/app1'):
            resp = self.view.aihub_service_delete(4)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers['Location'], '/k8s/web/search/dev/aihub/app1')
        uninstall.assert_called_once()

    def test_web_redirects_to_gradio(self):
        aihub = type('A', (), {'id': 5, 'name': 'app1'})()
        self._ctx('/model_market/all/api/web/5')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'web_url', return_value='/gradio/aihub/app1/'):
            resp = self.view.aihub_web(5)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers['Location'], '/gradio/aihub/app1/')

    def test_permission_error_aborts_403(self):
        aihub = type('A', (), {'id': 6, 'name': 'app1'})()
        self._ctx('/model_market/all/api/notebook/6')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'create_notebook', side_effect=PermissionError('无项目组 public 权限')):
            with self.assertRaises(HTTPException) as ctx:
                self.view.aihub_notebook(6)
        self.assertEqual(ctx.exception.code, 403)

    def test_value_error_aborts_400(self):
        aihub = type('A', (), {'id': 7, 'name': 'app1'})()
        self._ctx('/model_market/all/api/service/7')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'deploy_web', side_effect=ValueError('未配置可用镜像')):
            with self.assertRaises(HTTPException) as ctx:
                self.view.aihub_service(7)
        self.assertEqual(ctx.exception.code, 400)

    def test_runtime_error_aborts_500(self):
        aihub = type('A', (), {'id': 8, 'name': 'app1'})()
        self._ctx('/model_market/all/api/train/8')
        with mock.patch.object(self.view, '_aihub_or_404', return_value=aihub), \
                mock.patch.object(aihub_actions, 'create_train_pipeline',
                                  side_effect=RuntimeError('缺少任务模板 model-register')):
            with self.assertRaises(HTTPException) as ctx:
                self.view.aihub_train(8)
        self.assertEqual(ctx.exception.code, 500)

    def test_missing_aihub_aborts_404(self):
        self._ctx('/model_market/all/api/web/999999')
        with mock.patch.object(view_aihub.db.session, 'query') as query:
            query.return_value.filter_by.return_value.first.return_value = None
            with self.assertRaises(HTTPException) as ctx:
                self.view._aihub_or_404(999999)
        self.assertEqual(ctx.exception.code, 404)

    def test_register_endpoint_upserts_card(self):
        aihub = type('A', (), {'id': 11, 'uuid': 'app1-v20270101', 'name': 'app1'})()
        ctx = app.test_request_context('/model_market/all/api/register', method='POST',
                                       data=json.dumps({'name': 'app1', 'label': 'a', 'describe': 'a',
                                                        'uuid': 'app1-v20270101'}),
                                       content_type='application/json')
        ctx.push()
        self.addCleanup(ctx.pop)
        g.user = _FakeUser()
        with mock.patch.object(aihub_actions, 'upsert_aihub_card', return_value=aihub):
            resp = self.view.aihub_register()
        body = resp.get_json()
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['result'], {'id': 11, 'uuid': 'app1-v20270101', 'name': 'app1'})

    def test_register_endpoint_with_payload(self):
        aihub = type('A', (), {'id': 12, 'uuid': 'card-v1', 'name': 'card'})()
        payload = {'name': 'card', 'label': '卡片', 'describe': '卡片', 'uuid': 'card-v1'}
        ctx = app.test_request_context('/model_market/all/api/register', method='POST',
                                       data=json.dumps(payload), content_type='application/json')
        ctx.push()
        self.addCleanup(ctx.pop)
        g.user = _FakeUser()
        with mock.patch.object(aihub_actions, 'upsert_aihub_card', return_value=aihub) as upsert:
            resp = self.view.aihub_register()
        self.assertEqual(resp.get_json()['status'], 0)
        self.assertEqual(upsert.call_args[0][0], payload)

    def test_register_endpoint_rejects_bad_payload(self):
        ctx = app.test_request_context('/model_market/all/api/register', method='POST',
                                       data=json.dumps([1, 2]), content_type='application/json')
        ctx.push()
        self.addCleanup(ctx.pop)
        g.user = _FakeUser()
        resp = self.view.aihub_register()
        self.assertEqual(resp.status_code, 400)

    def test_register_endpoint_maps_value_error_to_400(self):
        ctx = app.test_request_context('/model_market/all/api/register', method='POST',
                                       data=json.dumps({'name': 'x'}), content_type='application/json')
        ctx.push()
        self.addCleanup(ctx.pop)
        g.user = _FakeUser()
        with mock.patch.object(aihub_actions, 'upsert_aihub_card', side_effect=ValueError('缺少 uuid')):
            resp = self.view.aihub_register()
        self.assertEqual(resp.status_code, 400)
        self.assertIn('缺少 uuid', resp.get_json()['message'])

    def test_card_links_match_registered_routes(self):
        """卡片渲染的链接路径必须是真实注册的端点（无死链）。"""
        from myapp.utils.aihub_card import render_card_ops
        html = render_card_ops(0, 'online', available=True, aihub_id=42)
        rules = {r.rule for r in app.url_map.iter_rules()}
        for action in ('notebook', 'train', 'service'):
            url = '/model_market/all/api/%s/42' % action
            self.assertIn(url, html)
            self.assertIn('/model_market/all/api/%s/<int:aihub_id>' % action, rules)


if __name__ == '__main__':
    unittest.main()
