"""训练/开发/推理 SDK 对象：路径映射与 run/log/stop/reset/deploy/clear（HTTP 层 mock）。"""
import json
import os
import sys
import unittest
from unittest import mock

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from cubestudio.request import model_client
from cubestudio.train.task import (
    Images, InferenceService, Job_Template, MyUser, Notebook, Pipeline, Project,
    Repository, Task, TrainModel, User, Workflow,
)


class _Resp:
    def __init__(self, status_code=200, payload=None, text='', headers=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError('not json')
        return self._payload


def _list_body(items):
    return {'status': 0, 'result': {'data': items, 'count': len(items)}}


class PathsTest(unittest.TestCase):
    """SDK 对象 path 与服务端 route_base 对照（文档：SDK 对象与服务端接口对照表）。"""

    def test_paths(self):
        expected = {
            Project: '/project_modelview/api', Job_Template: '/job_template_modelview/api',
            Pipeline: '/pipeline_modelview/api', Task: '/task_modelview/api',
            Notebook: '/notebook_modelview/sdk', InferenceService: '/inferenceservice_modelview/api',
            TrainModel: '/training_model_modelview/api', Workflow: '/workflow_modelview/api',
            Images: '/images_modelview/api', Repository: '/repository_modelview/api',
            MyUser: '/users/api', User: '/users/api',
        }
        for cls, path in expected.items():
            self.assertEqual(cls.path, path, cls.__name__)


class ActionsTest(unittest.TestCase):

    def setUp(self):
        model_client.HOST = 'http://host:8080'
        model_client.TOKEN = 'tok'

    def test_task_run_stop_and_pipeline_run(self):
        calls = []

        def fake_raw(method, path, **kwargs):
            calls.append((method, path, kwargs))
            return _Resp(headers={'Location': '/pipeline_modelview/api/web/1'})

        task = Task({'id': 3, 'name': 'sdk-test1'})
        pipeline = Pipeline({'id': 1, 'name': 'p'})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw):
            task.run()
            task.stop()
            pipeline.run()
        self.assertEqual(calls[0][1], '/task_modelview/api/run/3')
        self.assertEqual(calls[1][1], '/task_modelview/api/clear/3')
        self.assertEqual(calls[2][1], '/pipeline_modelview/api/run_pipeline/1')
        for _method, _path, kwargs in calls:
            self.assertFalse(kwargs['allow_redirects'])

    def test_inference_service_deploy_and_clear(self):
        calls = []

        def fake_raw(method, path, **kwargs):
            calls.append(path)
            return _Resp(payload={'status': 0, 'message': 'success'})

        service = InferenceService({'id': 4, 'model_name': 'nginx', 'model_version': 'v1'})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw):
            body = service.deploy()
            service.clear()
        self.assertEqual(body['status'], 0)
        self.assertEqual(calls, ['/inferenceservice_modelview/api/deploy/prod/4',
                                 '/inferenceservice_modelview/api/clear/4'])

    def test_notebook_reset_waits_and_prints_url(self):
        show_calls = []

        def fake_raw(method, path, **kwargs):
            if '/reset/2' in path:
                return _Resp(status_code=302)
            if '/notebook_modelview/sdk/2' in path:
                show_calls.append(path)
                status = 'Running' if len(show_calls) >= 2 else 'Pending'
                return _Resp(payload={'status': 0, 'result': {
                    'id': 2, 'name': 'sdk-test', 'status': status,
                    'expand': json.dumps({'root': 'examples/a.ipynb'})}})
            raise AssertionError('unexpected path %s' % path)

        notebook = Notebook({'id': 2, 'name': 'sdk-test', 'expand': json.dumps({'root': 'examples/a.ipynb'})})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw), \
                mock.patch('cubestudio.train.task.time.sleep') as sleep:
            url = notebook.reset(timeout=30, interval=1)
        self.assertEqual(len(show_calls), 2)
        self.assertEqual(sleep.call_count, 1)
        self.assertEqual(url, 'http://host:8080/notebook/jupyter/sdk-test/lab/tree/examples/a.ipynb')

    def test_notebook_reset_times_out(self):
        def fake_raw(method, path, **kwargs):
            if '/reset/2' in path:
                return _Resp(status_code=302)
            return _Resp(payload={'status': 0, 'result': {'id': 2, 'name': 'n', 'status': 'Pending'}})

        notebook = Notebook({'id': 2, 'name': 'n'})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw), \
                mock.patch('cubestudio.train.task.time.sleep'), \
                mock.patch('cubestudio.train.task.time.time', side_effect=[0, 100, 200]):
            with self.assertRaises(TimeoutError):
                notebook.reset(timeout=10, interval=1)

    def test_task_log_reads_pod_log(self):
        def fake_raw(method, path, **kwargs):
            if path == '/task_modelview/api/log/3':
                return _Resp(status_code=302, headers={'Location': '/k8s/web/log/dev/pipeline/run-p-t-abc'})
            if path == '/k8s/read/log/dev/pipeline/run-p-t-abc':
                return _Resp(text='line1\nline2\n')
            raise AssertionError('unexpected path %s' % path)

        task = Task({'id': 3, 'name': 't'})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw), \
                mock.patch('sys.stdout'):
            text = task.log()
        self.assertEqual(text, 'line1\nline2\n')

    def test_task_log_without_running_pod_raises(self):
        def fake_raw(method, path, **kwargs):
            return _Resp(status_code=302, headers={'Location': '/pipeline_modelview/api/web/1'})

        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw):
            with self.assertRaises(RuntimeError):
                Task({'id': 3, 'name': 't'}).log()

    def test_task_log_follow_stops_when_stable(self):
        logs = ['a\n', 'ab\n', 'ab\n', 'ab\n']

        def fake_raw(method, path, **kwargs):
            if '/log/3' in path:
                return _Resp(status_code=302, headers={'Location': '/k8s/web/log/dev/pipeline/pod-1/container'})
            return _Resp(text=logs.pop(0))

        task = Task({'id': 3, 'name': 't'})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw), \
                mock.patch('cubestudio.train.task.time.sleep'), \
                mock.patch('sys.stdout'):
            text = task.log(follow=True, interval=0, stable_rounds=2, timeout=60)
        self.assertEqual(text, 'ab\n')

    def test_add_or_update_pipeline_with_project_object(self):
        calls = []

        def fake_raw(method, path, **kwargs):
            calls.append((method, path, kwargs))
            if method == 'GET':
                return _Resp(payload=_list_body([]))
            return _Resp(payload={'status': 0, 'result': {'id': 10, 'name': 'line'}})

        project = Project({'id': 7, 'name': 'public'})
        with mock.patch.object(model_client, 'request_raw', side_effect=fake_raw):
            pipeline = model_client.Client(Pipeline).add_or_update(name='line', describe='d', project=project)
        self.assertEqual(pipeline.id, 10)
        post = [c for c in calls if c[0] == 'POST'][0]
        self.assertEqual(post[2]['json_body'], {'name': 'line', 'describe': 'd', 'project': 7})


if __name__ == '__main__':
    unittest.main()
