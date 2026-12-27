import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_chat_prompt.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.config import CeleryConfig
from myapp.tasks.celery_app import celery_app
import myapp.tasks.schedules  # noqa: F401 触发任务注册


class TestBeatSchedule(unittest.TestCase):
    def test_three_tasks_scheduled(self):
        # beat_schedule 是 CeleryConfig 类属性（conf['CELERY_CONFIG']），键为下划线风格（值才是 task.delete_xxx 任务名）
        self.assertLessEqual(
            {'task_delete_notebook', 'task_push_workspace_size', 'task_adjust_node_resource'},
            set(CeleryConfig.beat_schedule.keys()))
        # 键存在且指向正确任务名
        for key, task_name in (
                ('task_delete_notebook', 'task.delete_notebook'),
                ('task_push_workspace_size', 'task.push_workspace_size'),
                ('task_adjust_node_resource', 'task.adjust_node_resource')):
            self.assertEqual(CeleryConfig.beat_schedule[key]['task'], task_name)
        # BUG-008: 状态校正任务入表并可被 beat 调度
        self.assertEqual(CeleryConfig.beat_schedule['task_reconcile_workflow_status']['task'],
                         'task.reconcile_workflow_status')

    def test_tasks_registered(self):
        for name in ('task.delete_notebook', 'task.push_workspace_size', 'task.adjust_node_resource'):
            self.assertIn(name, celery_app.tasks)
        self.assertIn('task.reconcile_workflow_status', celery_app.tasks)


if __name__ == '__main__':
    unittest.main()
