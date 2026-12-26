"""run_pipeline 的 k8s 异常必须上抛（铁律 5：禁止 catch-and-swallow）。

回归背景（2026-12-25 k3s 运行侧部署排障）：argo CRD 不存在时 create_crd
抛异常被内部 print(e) 吞掉，pipeline_argo_id 照常回写 DB，呈现「假成功」。
两个调用方（view_pipeline 视图、schedules 定时调度）各自有错误处理，
内部吞异常只会让真实失败静默化。
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_pipeline_priority.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app
from myapp.views.view_pipeline import run_pipeline


def _pipeline():
    return SimpleNamespace(
        name='p-test',
        project=SimpleNamespace(cluster={'KUBECONFIG': ''}, pipeline_namespace='pipeline'),
        namespace='pipeline',
    )


class TestRunPipelinePropagatesK8sError(unittest.TestCase):
    def test_create_crd_failure_raises(self):
        """create_crd 失败属于系统错误，必须抛给调用方，不得静默返回 crd_name"""
        with app.app_context():
            workflow_json = {'metadata': {'name': 'wf-x', 'namespace': 'pipeline'}}
            with patch('myapp.utils.py.py_k8s.K8s') as mock_k8s:
                inst = mock_k8s.return_value
                inst.get_one_crd.return_value = None
                inst.create_crd.side_effect = RuntimeError('crd create failed')
                with self.assertRaises(RuntimeError):
                    run_pipeline(_pipeline(), workflow_json)


if __name__ == '__main__':
    unittest.main()
