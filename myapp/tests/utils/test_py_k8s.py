import contextlib
import io
import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_service_pipeline_template.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock

from myapp.utils.py.py_k8s import K8s


class TestGetNodeRaiseOnError(unittest.TestCase):

    @staticmethod
    def _k8s_with_failing_list_node():
        # 跳过 __init__（不加载 kubeconfig），只造出 list_node 会连接失败的实例
        k8s = object.__new__(K8s)
        k8s.cluster_name = 'dev'
        k8s.v1 = mock.Mock()
        k8s.v1.list_node.side_effect = ConnectionError('connection refused')
        return k8s

    def test_raise_on_error_propagates_connection_error(self):
        # 连接失败属于系统错误，strict 契约下必须上抛，而不是吞成空列表
        k8s = self._k8s_with_failing_list_node()
        with self.assertRaises(ConnectionError):
            k8s.get_node(raise_on_error=True)

    def test_default_still_swallows_and_returns_empty(self):
        # 默认契约保持不变：打日志并返回 []，不影响既有调用方
        k8s = self._k8s_with_failing_list_node()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(k8s.get_node(), [])


if __name__ == '__main__':
    unittest.main()
