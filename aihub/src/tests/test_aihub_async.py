"""Celery + Redis 异步推理：开关判定、任务执行（eager 模式）、回调通知、查询/取消。"""
import os
import sys
import unittest
from unittest import mock

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from cubestudio.aihub.model import Field, Field_type, Model
from cubestudio.aihub.web import celery_app as ca


class _Model(Model):
    name = 'async-demo'
    has_load = False

    def load_model(self, save_model_dir=None, **kwargs):
        self.model = object()

    def inference(self, text, **kwargs):
        if text == 'boom':
            raise RuntimeError('推理失败')
        return [{'text': 'echo:' + text}]


class EnabledTest(unittest.TestCase):

    def test_disabled_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('REDIS_URL', None)
            self.assertFalse(ca.is_enabled())

    def test_disabled_for_local_default(self):
        with mock.patch.dict(os.environ, {'REDIS_URL': 'redis://localhost:6379/0'}):
            self.assertFalse(ca.is_enabled())

    def test_enabled_with_configured_redis(self):
        with mock.patch.dict(os.environ, {'REDIS_URL': 'redis://redis.kubeflow:6379/0'}):
            self.assertTrue(ca.is_enabled())

    def test_queue_name_uses_appname(self):
        with mock.patch.dict(os.environ, {'APPNAME': 'my-app'}):
            self.assertEqual(ca.queue_name(), 'my-app')


class TaskTest(unittest.TestCase):

    def setUp(self):
        ca.set_model(_Model())
        self.orig_eager = ca.celery_app.conf.task_always_eager
        ca.celery_app.conf.task_always_eager = True
        ca.celery_app.conf.task_eager_propagates = True
        self.addCleanup(self._restore)

    def _restore(self):
        ca.celery_app.conf.task_always_eager = self.orig_eager
        ca.set_model(None)

    def test_task_success_and_callback(self):
        with mock.patch.object(ca, '_notify_callback') as notify:
            result = ca.inference_task.apply(kwargs={'params': {'text': 'hi'},
                                                     'callback_url': 'http://cb/hook'}).get()
        self.assertEqual(result, {'status': 0, 'result': [{'text': 'echo:hi'}]})
        notify.assert_called_once()
        payload = notify.call_args[0][1]
        self.assertEqual(payload['state'], 'SUCCESS')
        self.assertEqual(payload['result'], result)

    def test_task_failure_notifies_and_raises(self):
        with mock.patch.object(ca, '_notify_callback') as notify:
            with self.assertRaises(RuntimeError):
                ca.inference_task.apply(kwargs={'params': {'text': 'boom'},
                                                'callback_url': 'http://cb/hook'}).get()
        notify.assert_called_once()
        self.assertEqual(notify.call_args[0][1]['state'], 'FAILURE')
        self.assertIn('推理失败', notify.call_args[0][1]['error'])

    def test_notify_callback_posts_json(self):
        class _Resp:
            status_code = 200

        with mock.patch('requests.post', return_value=_Resp()) as post:
            ok = ca._notify_callback('http://cb/hook', {'task_id': 't1', 'state': 'SUCCESS'})
        self.assertTrue(ok)
        post.assert_called_once()
        self.assertEqual(post.call_args[1]['json'], {'task_id': 't1', 'state': 'SUCCESS'})

    def test_notify_callback_failure_is_logged_not_raised(self):
        class _Resp:
            status_code = 500

        with mock.patch('requests.post', return_value=_Resp()) as post:
            ok = ca._notify_callback('http://cb/hook', {'task_id': 't1'})
        self.assertFalse(ok)
        post.assert_called_once()

    def test_submit_inference_requires_redis(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('REDIS_URL', None)
            with self.assertRaises(RuntimeError):
                ca.submit_inference({'text': 'x'})

    def test_submit_inference_returns_task_id(self):
        fake = mock.Mock(id='task-123')
        with mock.patch.dict(os.environ, {'REDIS_URL': 'redis://redis:6379/0', 'APPNAME': 'app1'}), \
                mock.patch.object(ca.inference_task, 'apply_async', return_value=fake) as async_call:
            task_id = ca.submit_inference({'text': 'x'}, callback_url='http://cb')
        self.assertEqual(task_id, 'task-123')
        async_call.assert_called_once_with(kwargs={'params': {'text': 'x'}, 'callback_url': 'http://cb'},
                                           queue='app1')


class QueryCancelTest(unittest.TestCase):

    def test_query_tasks_states(self):
        states = {'a': ('SUCCESS', {'status': 0, 'result': []}),
                  'b': ('PROCESSING', None),
                  'c': ('FAILURE', RuntimeError('boom'))}

        class _AR:
            def __init__(self, task_id, app=None):
                self.state, self.result = states[task_id]
                self.info = self.result

        with mock.patch('celery.result.AsyncResult', _AR):
            data = ca.query_tasks(['a', 'b', 'c'])
        self.assertEqual(data[0], {'task_id': 'a', 'state': 'SUCCESS', 'result': {'status': 0, 'result': []}})
        self.assertEqual(data[1], {'task_id': 'b', 'state': 'PROCESSING'})
        self.assertEqual(data[2]['state'], 'FAILURE')
        self.assertIn('boom', data[2]['error'])

    def test_cancel_tasks_only_non_terminal(self):
        class _AR:
            def __init__(self, task_id, app=None):
                self.state = 'SUCCESS' if task_id == 'done' else 'PROCESSING'

        with mock.patch('celery.result.AsyncResult', _AR), \
                mock.patch.object(ca.celery_app, 'control') as control:
            cancelled, rejected = ca.cancel_tasks(['run', 'done'])
        self.assertEqual(cancelled, ['run'])
        self.assertEqual(rejected, ['done'])
        control.revoke.assert_called_once_with('run', terminate=True)


class WorkerLoadTest(unittest.TestCase):

    def test_worker_loads_app_py_model(self):
        import tempfile
        tmp = tempfile.mkdtemp(prefix='aihub_worker_')
        app_file = os.path.join(tmp, 'app.py')
        with open(app_file, 'w', encoding='utf-8') as f:
            f.write('from cubestudio.aihub.model import Model\n'
                    'class M(Model):\n'
                    '    name = "worker-demo"\n'
                    '    def load_model(self, save_model_dir=None, **kwargs):\n'
                    '        self.model = "ok"\n'
                    'model = M()\n')
        try:
            ca.set_model(None)
            with mock.patch.dict(os.environ, {'AIHUB_APP_DIR': tmp}):
                loaded = ca.get_model()
            self.assertEqual(loaded.name, 'worker-demo')
            self.assertTrue(loaded.has_load)
        finally:
            ca.set_model(None)
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
