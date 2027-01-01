"""L49-7 补缺单测：Workflow 暂停/恢复（Argo CRD spec.suspend）+ expired_limit 清理纯函数。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_workflow_ops.py'
"""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from kubernetes.client.rest import ApiException

from myapp.utils import workflow_ops as ops


class _FakeCustomObjectsApi:
    def __init__(self, phase='Running', status=404):
        self.phase = phase
        self.status = status
        self.patch_calls = []

    def get_namespaced_custom_object(self, **kwargs):
        if self.status != 200:
            raise ApiException(status=self.status, reason='err')
        return {'metadata': {'name': kwargs['name']}, 'status': {'phase': self.phase}}

    def patch_namespaced_custom_object(self, **kwargs):
        self.patch_calls.append(kwargs)
        return kwargs['body']


class TestSuspendResume(unittest.TestCase):
    def test_build_suspend_patch(self):
        self.assertEqual(ops.build_suspend_patch(True), {'spec': {'suspend': True}})
        self.assertEqual(ops.build_suspend_patch(0), {'spec': {'suspend': False}})

    def test_pause_workflow(self):
        api = _FakeCustomObjectsApi(phase='Running', status=200)
        k8s = SimpleNamespace(CustomObjectsApi=api)
        result = ops.pause_workflow(k8s, 'pipeline', 'wf-1')
        self.assertEqual(result, {'name': 'wf-1', 'namespace': 'pipeline', 'suspended': True,
                                  'already_suspended': False})
        call = api.patch_calls[0]
        self.assertEqual(call['group'], 'argoproj.io')
        self.assertEqual(call['version'], 'v1alpha1')
        self.assertEqual(call['plural'], 'workflows')
        self.assertEqual(call['namespace'], 'pipeline')
        self.assertEqual(call['name'], 'wf-1')
        self.assertEqual(call['body'], {'spec': {'suspend': True}})

    def test_pause_already_suspended(self):
        api = _FakeCustomObjectsApi(phase='Suspended', status=200)
        result = ops.pause_workflow(SimpleNamespace(CustomObjectsApi=api), 'pipeline', 'wf-1')
        self.assertTrue(result['already_suspended'])

    def test_pause_terminal_rejected(self):
        for phase in ('Succeeded', 'Failed', 'Error', 'Deleted'):
            api = _FakeCustomObjectsApi(phase=phase, status=200)
            with self.assertRaises(ValueError, msg=phase):
                ops.pause_workflow(SimpleNamespace(CustomObjectsApi=api), 'pipeline', 'wf-1')
            self.assertEqual(api.patch_calls, [])

    def test_missing_workflow_raises_value_error(self):
        api = _FakeCustomObjectsApi(status=404)
        with self.assertRaises(ValueError):
            ops.pause_workflow(SimpleNamespace(CustomObjectsApi=api), 'pipeline', 'wf-1')

    def test_other_error_raises(self):
        api = _FakeCustomObjectsApi(status=500)
        with self.assertRaises(ApiException):
            ops.pause_workflow(SimpleNamespace(CustomObjectsApi=api), 'pipeline', 'wf-1')

    def test_resume_workflow(self):
        api = _FakeCustomObjectsApi(phase='Suspended', status=200)
        result = ops.resume_workflow(SimpleNamespace(CustomObjectsApi=api), 'pipeline', 'wf-1')
        self.assertEqual(result['suspended'], False)
        self.assertTrue(result['was_suspended'])
        self.assertEqual(api.patch_calls[0]['body'], {'spec': {'suspend': False}})

    def test_resume_terminal_rejected(self):
        api = _FakeCustomObjectsApi(phase='Failed', status=200)
        with self.assertRaises(ValueError):
            ops.resume_workflow(SimpleNamespace(CustomObjectsApi=api), 'pipeline', 'wf-1')

    def test_set_suspend_validates_name(self):
        api = _FakeCustomObjectsApi()
        with self.assertRaises(ValueError):
            ops.set_workflow_suspend(SimpleNamespace(CustomObjectsApi=api), '', 'wf-1', True)


class TestExpiredLimit(unittest.TestCase):
    def _timeruns(self):
        return [
            {'run_id': 'run-1', 'execution_date': '2027-01-01 08:00:00'},
            {'run_id': 'run-3', 'execution_date': '2027-01-01 10:00:00'},
            {'run_id': 'run-2', 'execution_date': '2027-01-01 09:00:00'},
            {'run_id': 'run-4', 'execution_date': '2027-01-01 11:00:00'},
        ]

    def test_latest_run_ids(self):
        self.assertEqual(ops.latest_run_ids(self._timeruns(), 2), ['run-4', 'run-3'])
        self.assertEqual(ops.latest_run_ids(self._timeruns(), 0), [])
        self.assertEqual(ops.latest_run_ids(self._timeruns(), 10),
                         ['run-4', 'run-3', 'run-2', 'run-1'])

    def test_select_expired_run_ids(self):
        self.assertEqual(ops.select_expired_run_ids(self._timeruns(), 2), ['run-2', 'run-1'])
        self.assertEqual(ops.select_expired_run_ids(self._timeruns(), 0), [])
        self.assertEqual(ops.select_expired_run_ids(self._timeruns(), 3), ['run-1'])
        self.assertEqual(ops.select_expired_run_ids(self._timeruns(), 10), [])

    def test_objects_supported_and_empty_run_ids_skipped(self):
        objs = [
            SimpleNamespace(run_id='a', execution_date='2027-01-01 01:00:00'),
            SimpleNamespace(run_id='', execution_date='2027-01-01 02:00:00'),
            SimpleNamespace(run_id='b', execution_date='2027-01-01 03:00:00'),
        ]
        self.assertEqual(ops.latest_run_ids(objs, 1), ['b'])
        self.assertEqual(ops.select_expired_run_ids(objs, 1), ['a'])

    def test_cleanup_expired_workflows(self):
        calls = []

        class FakeK8s:
            def delete_workflow(self, **kwargs):
                calls.append(kwargs)

        crd_info = {'workflow': {'group': 'argoproj.io'}}
        deleted = ops.cleanup_expired_workflows(FakeK8s(), crd_info, 'pipeline', ['run-1', 'run-2'])
        self.assertEqual(deleted, ['run-1', 'run-2'])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]['all_crd_info'], crd_info)
        self.assertEqual(calls[0]['run_id'], 'run-1')

    def test_cleanup_propagates_error(self):
        class BrokenK8s:
            def delete_workflow(self, **kwargs):
                raise RuntimeError('k8s down')

        with self.assertRaises(RuntimeError):
            ops.cleanup_expired_workflows(BrokenK8s(), {}, 'pipeline', ['run-1'])


class TestBackfillTime(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(ops.validate_backfill_time(''), '')
        self.assertEqual(ops.validate_backfill_time(None), '')
        self.assertEqual(ops.validate_backfill_time('2027-01-01 08:00:00'), '2027-01-01 08:00:00')
        with self.assertRaises(ValueError):
            ops.validate_backfill_time('2027/01/01')


if __name__ == '__main__':
    unittest.main()
