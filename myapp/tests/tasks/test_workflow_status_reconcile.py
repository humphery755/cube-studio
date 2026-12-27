"""BUG-008 后端半边回归：pod 卡在镜像拉取异常态(ImagePullBackOff 等)时，平台运行视图不应
长期 Pending，后台 reconcile 应把 Workflow/RunHistory 校正为 Failed 并给出诊断原因。

k8s 交互 mock 单测：不碰真实集群。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/tasks -p test_workflow_status_reconcile.py'
"""
import datetime
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, db
from myapp.models.model_job import Workflow, RunHistory
from myapp.tasks import schedules
from myapp.tasks.schedules import _classify_abnormal_pods, reconcile_workflow_status


def _wf(status='Pending', name='wf-x', cluster='dev', namespace='pipeline',
        status_more=None, labels=None, info_json=None):
    labels = labels if labels is not None else {"run-id": "r123", "pipeline-id": "1"}
    return Workflow(
        name=name, cluster=cluster, namespace=namespace,
        create_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        change_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        status=status, labels=json.dumps(labels, ensure_ascii=False),
        spec='{}', status_more=status_more or '{}', username='admin',
        info_json=info_json or '{}', annotations='{}', project_id=1,
    )


def _pod(name='wf-x-main-123', substatus='ImagePullBackOff'):
    return {'name': name, 'pod_substatus': substatus, 'status': 'Pending', 'status_more': {}}


class ClassifyAbnormalTest(unittest.TestCase):
    def test_imagepull_reason_detected(self):
        self.assertEqual(_classify_abnormal_pods([_pod(substatus='ImagePullBackOff')]),
                         'ImagePullBackOff')

    def test_errimage_and_crashloop_detected(self):
        self.assertEqual(_classify_abnormal_pods([_pod(substatus='ErrImagePull')]), 'ErrImagePull')
        self.assertEqual(_classify_abnormal_pods([_pod(substatus='CrashLoopBackOff')]), 'CrashLoopBackOff')

    def test_normal_pending_not_flagged(self):
        # 正常调度等待 / 初始化 / 运行中：不是镜像异常，不应触发 Failed
        self.assertIsNone(_classify_abnormal_pods([_pod(substatus='ContainerCreating')]))
        self.assertIsNone(_classify_abnormal_pods([_pod(substatus='PodInitializing')]))
        self.assertIsNone(_classify_abnormal_pods([_pod(substatus='Running')]))
        self.assertIsNone(_classify_abnormal_pods([]))

    def test_terminated_pod_not_flagged(self):
        self.assertIsNone(_classify_abnormal_pods([_pod(substatus='Completed')]))


class ReconcileWorkflowStatusTest(unittest.TestCase):
    def setUp(self):
        self.ids = []

    def tearDown(self):
        db.session.rollback()
        if self.ids:
            db.session.query(Workflow).filter(Workflow.id.in_(self.ids)).delete(synchronize_session=False)
        db.session.query(RunHistory).filter(RunHistory.run_id == 'r123').delete(synchronize_session=False)
        db.session.commit()

    def _seed_wf(self, **kw):
        wf = _wf(**kw)
        db.session.add(wf)
        db.session.commit()
        self.ids.append(wf.id)
        return wf

    def test_imagepull_workflow_marked_failed_with_reason(self):
        self._seed_wf()
        rh = RunHistory(run_id='r123', pipeline_id=1, status='created',
                        created_on=datetime.datetime.now(),
                        execution_date=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                        pipeline_file='{}')
        db.session.add(rh)
        db.session.commit()

        k8s = mock.Mock()
        k8s.get_pods.return_value = [_pod()]
        with mock.patch.object(schedules, 'K8s', return_value=k8s):
            reconcile_workflow_status()

        db.session.rollback()
        wf = db.session.query(Workflow).filter(Workflow.id.in_(self.ids)).first()
        self.assertEqual(wf.status, 'Failed')
        self.assertIn('ImagePullBackOff', json.loads(wf.info_json).get('reconcile_note', ''))
        rh2 = db.session.query(RunHistory).filter_by(run_id='r123').first()
        self.assertEqual(rh2.status, 'Failed')

    def test_terminal_workflow_not_reset_to_failed(self):
        # 已 Failed/Deleted 的终态不应被 reconcile 改写
        self._seed_wf(status='Failed')
        k8s = mock.Mock()
        k8s.get_pods.return_value = [_pod()]
        with mock.patch.object(schedules, 'K8s', return_value=k8s):
            reconcile_workflow_status()
        db.session.rollback()
        wf = db.session.query(Workflow).filter(Workflow.id.in_(self.ids)).first()
        self.assertEqual(wf.status, 'Failed')
        self.assertNotIn('ImagePullBackOff', json.loads(wf.info_json or '{}'))

    def test_normal_pending_workflow_left_pending(self):
        self._seed_wf()
        k8s = mock.Mock()
        k8s.get_pods.return_value = [_pod(substatus='ContainerCreating')]
        with mock.patch.object(schedules, 'K8s', return_value=k8s):
            reconcile_workflow_status()
        db.session.rollback()
        wf = db.session.query(Workflow).filter(Workflow.id.in_(self.ids)).first()
        self.assertEqual(wf.status, 'Pending')


class StopConsistencyTest(unittest.TestCase):
    """BUG-008 stop 一致性：删除失败必须反馈且不落 Deleted（不假成功）；
    删除成功同步 RunHistory；无 pipeline 实例按 cluster 回退 kubeconfig 不静默失败。"""

    def setUp(self):
        self.ids = []
        self.rh = RunHistory(run_id='r123', pipeline_id=1, status='created',
                             created_on=datetime.datetime.now(),
                             execution_date=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                             pipeline_file='{}')
        db.session.add(self.rh)
        db.session.commit()

    def tearDown(self):
        db.session.rollback()
        if self.ids:
            db.session.query(Workflow).filter(Workflow.id.in_(self.ids)).delete(synchronize_session=False)
        db.session.query(RunHistory).filter(RunHistory.run_id == 'r123').delete(synchronize_session=False)
        db.session.commit()

    def _seed_wf(self, labels=None):
        wf = _wf(labels=labels if labels is not None else {"run-id": "r123", "pipeline-id": "1"})
        db.session.add(wf)
        db.session.commit()
        self.ids.append(wf.id)
        return wf

    def _view(self):
        from myapp import appbuilder
        for v in appbuilder.baseviews:
            if v.__class__.__name__ == 'Workflow_ModelView_Api':
                return v
        raise RuntimeError('Workflow_ModelView_Api 未注册')

    def test_stop_success_marks_deleted_and_syncs_runhistory(self):
        wf = self._seed_wf()
        k8s = mock.Mock()
        with mock.patch('myapp.views.view_workflow.py_k8s.K8s', return_value=k8s):
            self._view().delete_more(wf)
        db.session.rollback()
        wf = db.session.query(Workflow).filter(Workflow.id == wf.id).first()
        self.assertEqual(wf.status, 'Deleted')
        rh = db.session.query(RunHistory).filter_by(run_id='r123').first()
        self.assertEqual(rh.status, 'Deleted')

    def test_stop_failure_raises_not_marked_deleted(self):
        # k8s 删除失败：delete_more 上抛（不再吞异常），DB 状态不被假标 Deleted
        wf = self._seed_wf()
        k8s = mock.Mock()
        k8s.delete_workflow.side_effect = RuntimeError('cluster unreachable')
        with mock.patch('myapp.views.view_workflow.py_k8s.K8s', return_value=k8s):
            with self.assertRaises(RuntimeError):
                self._view().delete_more(wf)
        db.session.rollback()
        wf = db.session.query(Workflow).filter(Workflow.id == wf.id).first()
        self.assertNotEqual(wf.status, 'Deleted')
        self.assertEqual(wf.status, 'Pending')

    def test_pipeline_less_workflow_uses_cluster_fallback(self):
        # 无 pipeline-id 的实例：kubeconfig 按 workflow.cluster 回退，stop 不再静默失败
        wf = self._seed_wf(labels={"run-id": "r123"})
        self.assertIsNone(wf.pipeline)
        k8s = mock.Mock()
        from myapp import conf
        with mock.patch.dict(conf, {'CLUSTERS': {'dev': {'KUBECONFIG': '/tmp/kc'}}, 'CRD_INFO': {}}):
            with mock.patch('myapp.views.view_workflow.py_k8s.K8s', return_value=k8s) as k8s_cls:
                self._view().delete_more(wf)
        k8s_cls.assert_called_once_with('/tmp/kc')
        db.session.rollback()
        wf = db.session.query(Workflow).filter(Workflow.id == wf.id).first()
        self.assertEqual(wf.status, 'Deleted')



import unittest as _unittest_mod


class StopAllResponseShape(_unittest_mod.TestCase):
    """BUG-008 前端半边：FAB @action 是 AJAX 调用，stop_all 返回 redirect 会让
    前端 action 回调拿到整页 HTML 而无任何反馈（「点击无响应」）；须对齐
    muldelete 的 JSON 返回形态。"""

    def test_stop_all_returns_json_not_redirect(self):
        from unittest import mock
        from flask import g
        from types import SimpleNamespace
        from myapp.views.view_workflow import Workflow_ModelView_Base

        with app.test_request_context('/workflow_modelview/action/stop_all', method='POST'):
            g.user = SimpleNamespace(username='admin', id=1, is_admin=lambda: True, get_id=lambda: 1)
            item = SimpleNamespace(id=1, name='wf-a', username='admin', get_id=lambda: 1)
            with mock.patch.object(Workflow_ModelView_Base, 'base_muldelete') as m:
                m.return_value = None
                resp = Workflow_ModelView_Base.stop_all(Workflow_ModelView_Base(), [item])
            import json as _json
            try:
                payload = _json.loads(resp)
                self.assertIn('success', payload)
            except (TypeError, ValueError):
                self.fail('stop_all 返回非 JSON（疑似 redirect）: %r' % (resp,))


if __name__ == '__main__':
    unittest.main()
