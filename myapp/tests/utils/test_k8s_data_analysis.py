"""K8s 提交工具（k8s_data_analysis）单测：ConfigMap/Job 构造、错误上抛、删除幂等。"""
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from kubernetes.client.rest import ApiException

from myapp import conf
from myapp.utils import k8s_data_analysis as kda

DAG = {
    'extract': {'task_id': '11', 'template': 'csv_read', 'upstream': [], 'task-config': {'path': '/data/a.csv'}},
    'load': {'task_id': '12', 'template': 'filter_rows', 'upstream': ['extract'], 'task-config': {}},
}


def make_pipeline(dag_json=None, config='{"alert":{}}', name='demo', pid=5):
    return SimpleNamespace(
        id=pid,
        name=name,
        dag_json=json.dumps(DAG, ensure_ascii=False) if dag_json is None else dag_json,
        config=config,
        created_by=SimpleNamespace(username='alice'),
        project=SimpleNamespace(name='proj', cluster={}),
    )


class FakeCore:
    def __init__(self):
        self.configmaps = []
        self.replaced = []
        self.deleted = []
        self.list_items = []
        self.create_side_effect = None

    def create_namespaced_config_map(self, namespace, body):
        if self.create_side_effect is not None:
            raise self.create_side_effect
        self.configmaps.append((namespace, body))

    def replace_namespaced_config_map(self, name, namespace, body):
        self.replaced.append((name, namespace, body))

    def delete_namespaced_config_map(self, name, namespace):
        self.deleted.append(name)

    def list_namespaced_config_map(self, namespace, label_selector):
        self.list_selector = label_selector
        return SimpleNamespace(items=self.list_items)


class FakeBatch:
    def __init__(self):
        self.jobs = []
        self.deleted = []
        self.list_items = []
        self.create_side_effect = None
        self.delete_side_effect = None

    def create_namespaced_job(self, namespace, body):
        if self.create_side_effect is not None:
            raise self.create_side_effect
        self.jobs.append((namespace, body))

    def delete_namespaced_job(self, name, namespace, propagation_policy=None):
        if self.delete_side_effect is not None:
            raise self.delete_side_effect
        self.deleted.append((name, namespace, propagation_policy))

    def list_namespaced_job(self, namespace, label_selector):
        self.list_selector = label_selector
        return SimpleNamespace(items=self.list_items)


class K8sDataAnalysisBase(unittest.TestCase):
    conf_patch = {
        'DATA_ANALYSIS_IMAGE': 'registry.test/cube-studio/data-analysis-runner:20270101',
        'DATA_ANALYSIS_NAMESPACE': 'pipeline',
        'DATA_ANALYSIS_RESULTS_HOST_PATH': '/data/k8s/kubeflow/pipeline/pipeline_results',
        'HUBSECRET': ['hubsecret'],
        'IMAGE_PULL_POLICY': 'IfNotPresent',
        'DATA_ANALYSIS_CPU': '1',
        'DATA_ANALYSIS_MEMORY': '2Gi',
    }

    def setUp(self):
        self.core = FakeCore()
        self.batch = FakeBatch()
        patches = [
            mock.patch.dict(conf, self.conf_patch),
            mock.patch.object(kda, '_clients', return_value=(self.core, self.batch)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _submit(self, **kwargs):
        kwargs.setdefault('run_id', 'run123')
        kwargs.setdefault('now_ts', 1700000000)
        return kda.submit(make_pipeline(), **kwargs)


class SubmitTest(K8sDataAnalysisBase):
    def test_submit_creates_configmap_and_job(self):
        result = self._submit()
        self.assertEqual(result['namespace'], 'pipeline')
        self.assertEqual(result['run_id'], 'run123')
        self.assertIn('5', result['job_name'])
        self.assertIn('run123', result['job_name'])
        self.assertEqual(result['configmap_name'], result['job_name'][:56].rstrip('-') + '-dag')
        self.assertEqual(result['image'], self.conf_patch['DATA_ANALYSIS_IMAGE'])

        self.assertEqual(len(self.core.configmaps), 1)
        ns, cm_body = self.core.configmaps[0]
        self.assertEqual(ns, 'pipeline')
        self.assertEqual(cm_body['kind'], 'ConfigMap')
        self.assertEqual(cm_body['metadata']['name'], result['configmap_name'])
        self.assertEqual(cm_body['metadata']['namespace'], 'pipeline')
        self.assertEqual(set(cm_body['data'].keys()), {'dag.json', 'pipeline_config.json'})
        self.assertEqual(json.loads(cm_body['data']['dag.json']), DAG)
        self.assertEqual(cm_body['data']['pipeline_config.json'], '{"alert":{}}')
        labels = cm_body['metadata']['labels']
        self.assertEqual(labels['app'], result['job_name'])
        self.assertEqual(labels['pod-type'], 'data-analysis')
        self.assertEqual(labels['pipeline-id'], '5')
        self.assertEqual(labels['run-id'], 'run123')
        self.assertEqual(labels['user'], 'alice')

        self.assertEqual(len(self.batch.jobs), 1)
        ns, job_body = self.batch.jobs[0]
        self.assertEqual(ns, 'pipeline')
        self.assertEqual(job_body['apiVersion'], 'batch/v1')
        self.assertEqual(job_body['kind'], 'Job')
        self.assertEqual(job_body['metadata']['name'], result['job_name'])
        self.assertEqual(job_body['metadata']['namespace'], 'pipeline')
        self.assertEqual(job_body['spec']['backoffLimit'], 0)
        pod_spec = job_body['spec']['template']['spec']
        self.assertEqual(pod_spec['restartPolicy'], 'Never')
        self.assertEqual(pod_spec['imagePullSecrets'], [{'name': 'hubsecret'}])
        container = pod_spec['containers'][0]
        self.assertEqual(container['image'], self.conf_patch['DATA_ANALYSIS_IMAGE'])
        self.assertEqual(container['command'], ['python', '/app/runner.py', '/etc/dag/dag.json'])
        mounts = {m['name']: m for m in container['volumeMounts']}
        self.assertEqual(mounts['dag-config']['mountPath'], '/etc/dag')
        self.assertTrue(mounts['dag-config']['readOnly'])
        self.assertEqual(mounts['pipeline-results']['mountPath'], '/pipeline_results')
        volumes = {v['name']: v for v in pod_spec['volumes']}
        self.assertEqual(volumes['dag-config']['configMap']['name'], result['configmap_name'])
        self.assertEqual(volumes['pipeline-results']['hostPath']['path'],
                         self.conf_patch['DATA_ANALYSIS_RESULTS_HOST_PATH'])
        env = {item['name']: item['value'] for item in container['env']}
        self.assertEqual(env['PIPELINE_ID'], '5')
        self.assertEqual(env['PIPELINE_NAME'], 'demo')
        self.assertEqual(env['RUN_ID'], 'run123')
        self.assertEqual(env['CREATOR'], 'alice')
        self.assertEqual(env['PROJECT_NAME'], 'proj')
        self.assertEqual(env['NOW_TS'], '1700000000')

    def test_submit_custom_command_and_pod_type(self):
        command = ['python', '/app/etl_runner.py', '/etc/dag/dag.json']
        result = self._submit(pod_type='etl', command=command)
        pod_spec = self.batch.jobs[0][1]['spec']['template']['spec']
        self.assertEqual(pod_spec['containers'][0]['command'], command)
        self.assertEqual(result['job_name'], kda.job_name(5, 'run123'))
        self.assertEqual(self.batch.jobs[0][1]['metadata']['labels']['pod-type'], 'etl')

    def test_configmap_409_replaced(self):
        self.core.create_side_effect = ApiException(status=409, reason='AlreadyExists')
        self._submit()
        self.assertEqual(len(self.core.replaced), 1)
        self.assertEqual(self.core.replaced[0][0], self.core.replaced[0][2]['metadata']['name'])

    def test_job_create_error_raises_and_cleans_configmap(self):
        self.batch.create_side_effect = ApiException(status=500, reason='Boom')
        with self.assertRaises(ApiException):
            self._submit()
        self.assertEqual(len(self.core.deleted), 1)

    def test_configmap_create_error_propagates(self):
        self.core.create_side_effect = ApiException(status=403, reason='Forbidden')
        with self.assertRaises(ApiException):
            self._submit()
        self.assertEqual(self.batch.jobs, [])

    def test_validation_errors(self):
        cases = [
            (make_pipeline(dag_json='not-json'), 'JSON'),
            (make_pipeline(dag_json='[]'), 'JSON 对象'),
            (make_pipeline(dag_json='{}'), '无任务节点'),
            (make_pipeline(dag_json=json.dumps({'a': {'upstream': ['missing']}})), '上游不存在'),
            (make_pipeline(dag_json=json.dumps({'a': {'upstream': 'x'}})), 'upstream'),
            (make_pipeline(config='not-json'), 'config'),
        ]
        with mock.patch.object(kda, '_clients', return_value=(self.core, self.batch)):
            for pipeline, message in cases:
                with self.assertRaisesRegex(ValueError, message):
                    kda.submit(pipeline, run_id='bad')
        self.assertEqual(self.core.configmaps, [])
        self.assertEqual(self.batch.jobs, [])

    def test_default_pipeline_creator_from_pipeline(self):
        pipeline = make_pipeline()
        pipeline.created_by = None
        result = self._submit(username='bob')
        self.assertEqual(self.core.configmaps[0][1]['metadata']['labels']['user'], 'bob')
        self.assertEqual(result['namespace'], 'pipeline')


class NamingTest(unittest.TestCase):
    def test_job_name_sanitized_and_bounded(self):
        name = kda.job_name('P_01', 'Run_ID_ABC')
        self.assertEqual(name, 'data-analysis-p-01-run-id-abc')
        long_name = kda.job_name(1, 'x' * 100)
        self.assertLessEqual(len(long_name), 63)
        cm_name = kda.configmap_name(1, 'x' * 100)
        self.assertLessEqual(len(cm_name), 63)
        self.assertTrue(cm_name.endswith('-dag'))

    def test_image_and_namespace_defaults_and_override(self):
        with mock.patch.dict(conf, {'DATA_ANALYSIS_IMAGE': 'custom/image:1',
                                    'DATA_ANALYSIS_NAMESPACE': 'ns1'}):
            self.assertEqual(kda.image(), 'custom/image:1')
            self.assertEqual(kda.namespace(), 'ns1')
        old_image = conf.pop('DATA_ANALYSIS_IMAGE', None)
        env_backup = os.environ.pop('DATA_ANALYSIS_IMAGE', None)
        try:
            self.assertEqual(kda.image(), kda.DEFAULT_IMAGE)
            self.assertEqual(kda.image(), 'ccr.ccs.tencentyun.com/cube-studio/data-analysis-runner:20270101')
        finally:
            if old_image is not None:
                conf['DATA_ANALYSIS_IMAGE'] = old_image
            if env_backup is not None:
                os.environ['DATA_ANALYSIS_IMAGE'] = env_backup


class DeleteTest(K8sDataAnalysisBase):
    def _item(self, name, run_id='run123'):
        return SimpleNamespace(metadata=SimpleNamespace(name=name, labels={'run-id': run_id}))

    def test_delete_lists_by_labels_and_deletes(self):
        self.batch.list_items = [self._item('job-a')]
        self.core.list_items = [self._item('job-a-dag')]
        result = kda.delete(make_pipeline(), pod_type='data-analysis')
        self.assertEqual(self.batch.list_selector, 'pipeline-id=5,pod-type=data-analysis')
        self.assertEqual(self.core.list_selector, 'pipeline-id=5,pod-type=data-analysis')
        self.assertEqual(result['namespace'], 'pipeline')
        self.assertEqual(result['deleted_jobs'], ['job-a'])
        self.assertEqual(result['deleted_configmaps'], ['job-a-dag'])
        self.assertEqual(self.batch.deleted, [('job-a', 'pipeline', 'Background')])
        self.assertEqual(self.core.deleted, ['job-a-dag'])

    def test_delete_filters_by_run_id(self):
        self.batch.list_items = [self._item('job-a', 'run123'), self._item('job-b', 'other')]
        self.core.list_items = [self._item('job-a-dag', 'run123'), self._item('job-b-dag', 'other')]
        result = kda.delete(make_pipeline(), pod_type='data-analysis', run_id='run123')
        self.assertEqual(result['deleted_jobs'], ['job-a'])
        self.assertEqual(result['deleted_configmaps'], ['job-a-dag'])

    def test_delete_404_ignored_but_500_raised(self):
        self.batch.list_items = [self._item('job-a')]
        self.batch.delete_side_effect = ApiException(status=404, reason='NotFound')
        result = kda.delete(make_pipeline())
        self.assertEqual(result['deleted_jobs'], ['job-a'])
        self.batch.delete_side_effect = ApiException(status=500, reason='Boom')
        with self.assertRaises(ApiException):
            kda.delete(make_pipeline())

    def test_delete_list_error_raised(self):
        with mock.patch.object(self.batch, 'list_namespaced_job',
                               side_effect=ApiException(status=403, reason='Forbidden')):
            with self.assertRaises(ApiException):
                kda.delete(make_pipeline())


if __name__ == '__main__':
    unittest.main()
