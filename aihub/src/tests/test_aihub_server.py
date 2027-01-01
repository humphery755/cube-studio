"""AIHub Web 运行时（FastAPI）：同步推理 / 异步接口开关 / 自动化标注 / 结果文件 / Gradio 挂载。"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cubestudio.aihub.model import Field, Field_type, Model
from cubestudio.aihub.web import server


class _RuntimeModel(Model):
    name = 'rt-demo'
    label = '运行时演示'
    version = 'v20270101'
    inference_inputs = [Field(Field_type.text, name='text', label='文本', required=True)]
    inference_outputs = ['text', 'image']

    def __init__(self):
        self.has_load = False
        self.loaded = 0
        self.fail = False

    def load_model(self, save_model_dir=None, **kwargs):
        self.loaded += 1
        self.model = object()

    def inference(self, text, **kwargs):
        if self.fail:
            raise RuntimeError('推理炸了')
        return [{'text': 'echo:' + text, 'image': 'results/out.jpg'}]


class ServerTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='aihub_server_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        os.makedirs(os.path.join(self.tmp, 'results'))
        with open(os.path.join(self.tmp, 'results', 'out.jpg'), 'wb') as f:
            f.write(b'jpegdata')
        self.model = _RuntimeModel()
        self.app = server.create_app(self.model, mount_gradio=False, app_dir=self.tmp)
        self.client = TestClient(self.app)

    def test_sync_inference_success(self):
        resp = self.client.post('/aihub/rt-demo/api/model/rt-demo/version/v20270101/',
                                json={'text': 'hello'})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['result'][0]['text'], 'echo:hello')
        # 相对图片路径转为可访问 URL
        self.assertEqual(body['result'][0]['image'],
                         'http://testserver/aihub/rt-demo/api/result/results/out.jpg')
        self.assertEqual(self.model.loaded, 1)
        # 模型只加载一次
        self.client.post('/aihub/rt-demo/api/model/rt-demo/version/v20270101/', json={'text': 'again'})
        self.assertEqual(self.model.loaded, 1)

    def test_sync_inference_wrong_model_404(self):
        resp = self.client.post('/aihub/other/api/model/other/version/v1/', json={'text': 'x'})
        self.assertEqual(resp.status_code, 404)

    def test_sync_inference_invalid_json_400(self):
        resp = self.client.post('/aihub/rt-demo/api/model/rt-demo/version/v1/',
                                content='{bad', headers={'Content-Type': 'application/json'})
        self.assertEqual(resp.status_code, 400)

    def test_sync_inference_validation_error_400(self):
        resp = self.client.post('/aihub/rt-demo/api/model/rt-demo/version/v1/', json={'text': ''})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('必填', resp.json()['message'])

    def test_sync_inference_exception_500(self):
        self.model.fail = True
        resp = self.client.post('/aihub/rt-demo/api/model/rt-demo/version/v1/', json={'text': 'x'})
        self.assertEqual(resp.status_code, 500)
        self.assertIn('推理炸了', resp.json()['message'])

    def test_result_file_served_and_traversal_rejected(self):
        ok = self.client.get('/aihub/rt-demo/api/result/results/out.jpg')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.content, b'jpegdata')
        bad = self.client.get('/aihub/rt-demo/api/result/../../etc/passwd')
        self.assertIn(bad.status_code, (400, 403, 404))

    def test_health_endpoints(self):
        resp = self.client.get('/aihub/rt-demo/api/health/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['model'], 'rt-demo')
        self.assertEqual(self.client.get('/health').status_code, 200)

    def test_async_disabled_without_redis(self):
        with mock.patch.object(server.celery_app, 'is_enabled', return_value=False):
            post = self.client.post('/aihub/rt-demo/api/async/', json={'text': 'x'})
            get = self.client.get('/aihub/rt-demo/api/async/?task_ids=a')
            delete = self.client.request('DELETE', '/aihub/rt-demo/api/async/', json={'task_ids': ['a']})
        for resp in (post, get, delete):
            self.assertEqual(resp.status_code, 503)
            self.assertIn('REDIS_URL', resp.json()['message'])

    def test_async_submit_batch_with_callback(self):
        submitted = []

        def fake_submit(params, callback_url=None):
            submitted.append((params, callback_url))
            return 'task-%d' % len(submitted)

        with mock.patch.object(server.celery_app, 'is_enabled', return_value=True), \
                mock.patch.object(server.celery_app, 'submit_inference', side_effect=fake_submit):
            resp = self.client.post('/aihub/rt-demo/api/async/', json={
                'tasks': [{'text': 'a'}, {'text': 'b'}], 'callback_url': 'http://cb/hook'})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['task_ids'], ['task-1', 'task-2'])
        self.assertIn('已提交 2 个异步推理任务', body['message'])
        self.assertEqual(submitted[0], ({'text': 'a'}, 'http://cb/hook'))

    def test_async_submit_single_validates_params(self):
        with mock.patch.object(server.celery_app, 'is_enabled', return_value=True):
            resp = self.client.post('/aihub/rt-demo/api/async/', json={'text': ''})
        self.assertEqual(resp.status_code, 400)

    def test_async_query_requires_task_ids(self):
        with mock.patch.object(server.celery_app, 'is_enabled', return_value=True):
            resp = self.client.get('/aihub/rt-demo/api/async/')
        self.assertEqual(resp.status_code, 400)

    def test_async_query_returns_states(self):
        data = [{'task_id': 'a', 'state': 'SUCCESS', 'result': {'status': 0, 'result': []}}]
        with mock.patch.object(server.celery_app, 'is_enabled', return_value=True), \
                mock.patch.object(server.celery_app, 'query_tasks', return_value=data) as query:
            resp = self.client.get('/aihub/rt-demo/api/async/?task_ids=a,b')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data'], data)
        query.assert_called_once_with(['a', 'b'])

    def test_async_delete_reports_cancelled_and_rejected(self):
        with mock.patch.object(server.celery_app, 'is_enabled', return_value=True), \
                mock.patch.object(server.celery_app, 'cancel_tasks', return_value=(['a'], ['b'])):
            resp = self.client.request('DELETE', '/aihub/rt-demo/api/async/', json={'task_ids': ['a', 'b']})
        body = resp.json()
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['result']['cancelled'], ['a'])
        self.assertEqual(body['result']['not_cancelled'], ['b'])
        self.assertIn('无法取消', body['message'])

    def test_labelstudio_endpoints(self):
        self.assertEqual(self.client.get('/labelstudio/health').json(), {})
        setup = self.client.post('/labelstudio/setup', json={'access_token': 't', 'hostname': 'h', 'project': 1})
        self.assertEqual(setup.status_code, 200)
        self.assertEqual(self.model.labelstudio_config['access_token'], 't')

    def test_labelstudio_predict_not_implemented_returns_501(self):
        resp = self.client.post('/labelstudio/predict', json={'tasks': []})
        self.assertEqual(resp.status_code, 501)

    def test_labelstudio_predict_returns_results(self):
        self.model.labelstudio_predict = lambda **kwargs: {'results': [], 'model_version': 'v1'}
        resp = self.client.post('/labelstudio/predict', json={'tasks': [], 'label_config': '<View/>'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['model_version'], 'v1')

    def test_gradio_missing_raises_explicit(self):
        with mock.patch.dict(sys.modules, {'gradio': None}):
            with self.assertRaises(RuntimeError) as ctx:
                server.create_app(self.model, mount_gradio=True, app_dir=self.tmp)
            self.assertIn('gradio', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
