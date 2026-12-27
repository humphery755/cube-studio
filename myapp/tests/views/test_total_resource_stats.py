import json
import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder, db
from myapp.models.model_job import Workflow
from myapp.views.view_total_resource import (
    task_stats,
    task_stats_echart,
    task_stats_echart_parts,
    _workflow_phase,
    _parse_dt,
    _workflow_pipeline_id,
)

PREFIX = 'g35_fix_'


def _wf(name, phase, started, finished, username='user1', pid='9', status=None):
    return Workflow(
        name=name, namespace='pipeline', status=status or phase,
        labels=json.dumps({"pipeline-id": pid, "run-id": name}),
        status_more=json.dumps({"phase": phase, "startedAt": started, "finishedAt": finished}),
        username=username,
    )


def _cleanup():
    db.session.query(Workflow).filter(
        Workflow.name.like(PREFIX + '%')).delete(synchronize_session=False)
    db.session.commit()


class TestWorkflowParsers(unittest.TestCase):

    def test_parse_dt_variants(self):
        self.assertIsNotNone(_parse_dt('2026-12-27T10:00:00Z'))
        self.assertIsNotNone(_parse_dt('2026-12-27 10:00:00'))
        self.assertIsNone(_parse_dt(''))
        self.assertIsNone(_parse_dt('not a date'))

    def test_workflow_phase_prefers_status_more(self):
        wf = _wf(PREFIX + 'ph', 'Succeeded', None, None, status='Running')
        self.assertEqual(_workflow_phase(wf), 'Succeeded')

    def test_workflow_phase_falls_back_to_status(self):
        wf = _wf(PREFIX + 'ph2', '', None, None, status='Pending')
        self.assertEqual(_workflow_phase(wf), 'Pending')

    def test_pipeline_id_from_labels(self):
        wf = _wf(PREFIX + 'pid', 'Running', None, None, pid='123')
        self.assertEqual(_workflow_pipeline_id(wf), '123')


class TestTaskStats(unittest.TestCase):
    """统计数字与 workflow 表对账一致（构造 fixture 验证）。"""

    def setUp(self):
        _cleanup()
        db.session.add(_wf(PREFIX + 'a', 'Succeeded', '2026-12-27T10:00:00Z', '2026-12-27T10:30:00Z', pid='1'))   # 0.5h
        db.session.add(_wf(PREFIX + 'b', 'Succeeded', '2026-12-27T10:00:00Z', '2026-12-27T12:00:00Z', pid='1'))   # 2h
        db.session.add(_wf(PREFIX + 'c', 'Failed', '2026-12-27T09:00:00Z', '2026-12-27T15:00:00Z', pid='1'))     # 6h
        db.session.add(_wf(PREFIX + 'd', 'Running', '2026-12-27T10:00:00Z', '', pid='1'))                        # 队列中
        db.session.add(_wf(PREFIX + 'e', 'Pending', None, None, username='user2', pid='2'))                      # 队列中
        db.session.commit()

    def tearDown(self):
        _cleanup()

    def test_stats_reconcile_with_table(self):
        with app.app_context():
            stats = task_stats()
        # 对账：直接按相同口径数 workflow 表
        all_rows = db.session.query(Workflow).filter(Workflow.name.like(PREFIX + '%')).all()
        self.assertEqual(stats['total'], len(all_rows))
        self.assertEqual(stats['succeeded'], 2)
        self.assertEqual(stats['failed'], 1)
        self.assertEqual(stats['running'], 2)  # Running + Pending
        self.assertEqual(stats['success_rate'], 66.7)

    def test_duration_histogram_buckets(self):
        with app.app_context():
            stats = task_stats()
        # a:0.5h→<1h, b:2h→1-6h, c:6h→6-24h(6 不<6, 落入 6-24h), d/Running/Pending 不统计耗时
        by_label = {h['label']: h['count'] for h in stats['duration_histogram']}
        self.assertEqual(by_label, {'<1h': 1, '1-6h': 1, '6-24h': 1, '>24h': 0})

    def test_per_pipeline_breakdown(self):
        with app.app_context():
            stats = task_stats()
        self.assertEqual(stats['per_pipeline']['1']['total'], 4)
        self.assertEqual(stats['per_pipeline']['1']['Succeeded'], 2)
        self.assertEqual(stats['per_pipeline']['1']['queue'], 1)  # Running 的 d
        self.assertEqual(stats['per_pipeline']['2']['total'], 1)

    def test_scope_user_filters(self):
        with app.app_context():
            stats = task_stats(scope_user='user2')
        self.assertEqual(stats['total'], 1)
        self.assertEqual(stats['running'], 1)
        with app.app_context():
            stats_u1 = task_stats(scope_user='user1')
        self.assertEqual(stats_u1['total'], 4)

    def test_echart_option_runs(self):
        with app.app_context():
            stats = task_stats()
            option = task_stats_echart(stats)
        self.assertIn('耗时分布', option)
        self.assertIn('成功率', option)
        self.assertIn('<1h', option)
        self.assertIn('[1, 1, 1, 0]', option)


if __name__ == '__main__':
    unittest.main()