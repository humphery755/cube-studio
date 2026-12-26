# G1-5 操作历史补全：批量/清理类 action 补 @event_logger.log_this；log_this 失败请求同样落日志
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service
ensure_mysql_service()

from unittest import mock
from myapp import app, event_logger


class TestLogThisFailureLogging(unittest.TestCase):
    """log_this 换成 try/finally 语义后：失败请求也落日志，且 Log.status 可区分成败。"""

    def test_success_logs_status_0(self):
        logger = event_logger.__class__()
        # 打桩 log 避免真实写库；验证成功路径 status=0
        with mock.patch.object(logger, 'log') as log_mock:
            @logger.log_this
            def ok(x):
                return x + 1
            with app.test_request_context(query_string={'a': '1'}):
                with mock.patch('myapp.utils.log.g') as gm:
                    gm.user.get_id.return_value = 7
                    self.assertEqual(ok(1), 2)
            log_mock.assert_called_once()
            _, kwargs = log_mock.call_args
            self.assertEqual(kwargs['status'], 0)
            self.assertEqual(kwargs['a'], '1')

    def test_failure_logs_status_1_and_reraised(self):
        logger = event_logger.__class__()
        with mock.patch.object(logger, 'log') as log_mock:
            @logger.log_this
            def boom(x):
                raise ValueError('boom-%s' % x)
            with app.test_request_context(query_string={}):
                with mock.patch('myapp.utils.log.g') as gm:
                    gm.user.get_id.return_value = 7
                    with self.assertRaises(ValueError):
                        boom(2)
            # 失败同样落一条日志，status=1 区分成败，且异常原样上抛（禁 catch-and-swallow）
            log_mock.assert_called_once()
            _, kwargs = log_mock.call_args
            self.assertEqual(kwargs['status'], 1)

    def test_request_body_status_key_does_not_override(self):
        # 请求体带 status 键不得覆盖显式成败状态；其它 payload 键保留在 json 里
        logger = event_logger.__class__()
        with mock.patch.object(logger, 'log') as log_mock:
            @logger.log_this
            def ok():
                return 1
            with app.test_request_context(json={'status': 99, 'note': 'x'}):
                with mock.patch('myapp.utils.log.g') as gm:
                    gm.user.get_id.return_value = 8
                    ok()
            _, kwargs = log_mock.call_args
            self.assertEqual(kwargs['status'], 0)   # 显式成败状态（成功=0）优先
            self.assertEqual(kwargs['note'], 'x')   # 其余 payload 键照常落日志


class TestBatchActionsDecorated(unittest.TestCase):
    """批量/清理类 action 均已挂 @event_logger.log_this（functools.wraps 设置 __wrapped__）。"""

    def _assert_wrapped(self, fn):
        self.assertIsNotNone(getattr(fn, '__wrapped__', None),
                             '%s 未挂 event_logger.log_this' % getattr(fn, '__name__', fn))

    def test_notebook_batch_actions(self):
        from myapp.views.view_notebook import Notebook_ModelView_Base
        self._assert_wrapped(Notebook_ModelView_Base.stop_all)
        self._assert_wrapped(Notebook_ModelView_Base.muldelete)

    def test_pipeline_muldelete(self):
        from myapp.views.view_pipeline import Pipeline_ModelView_Base
        self._assert_wrapped(Pipeline_ModelView_Base.muldelete)

    def test_workflow_batch_actions(self):
        from myapp.views.view_workflow import Workflow_ModelView_Base
        self._assert_wrapped(Workflow_ModelView_Base.stop_all)
        self._assert_wrapped(Workflow_ModelView_Base.muldelete)

    def test_generic_base_muldelete(self):
        from myapp.views.base import DeleteMixin
        self._assert_wrapped(DeleteMixin.muldelete)

    def test_other_batch_muldelete(self):
        from myapp.views.view_log import LOG_ModelView_Api
        from myapp.views.view_runhistory import RunHistory_ModelView_Base
        from myapp.views.view_train_model import Training_Model_ModelView_Base
        from myapp.views.view_metadata import Metadata_table_ModelView_base
        from myapp.views.view_metadata_metric import Metadata_metric_ModelView_base
        from myapp.views.view_total_resource import Total_Resource_ModelView_Api
        self._assert_wrapped(LOG_ModelView_Api.muldelete)
        self._assert_wrapped(RunHistory_ModelView_Base.muldelete)
        self._assert_wrapped(Training_Model_ModelView_Base.muldelete)
        self._assert_wrapped(Metadata_table_ModelView_base.muldelete)
        self._assert_wrapped(Metadata_metric_ModelView_base.muldelete)
        self._assert_wrapped(Total_Resource_ModelView_Api.muldelete)


if __name__ == '__main__':
    unittest.main()