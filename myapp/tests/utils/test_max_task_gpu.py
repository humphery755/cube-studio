import os
import sys
import unittest
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_chat_prompt.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from myapp import app, conf
from myapp.utils.core import check_resource_gpu


class TestMaxTaskGpu(unittest.TestCase):
    def setUp(self):
        # 快照恢复，避免用例间 conf 污染
        self._had = 'MAX_TASK_GPU' in conf
        self._old = conf.get('MAX_TASK_GPU')

    def tearDown(self):
        if self._had:
            conf['MAX_TASK_GPU'] = self._old
        else:
            conf.pop('MAX_TASK_GPU', None)

    def test_conf_key(self):
        self.assertEqual(conf['MAX_TASK_GPU'], 8)

    def test_clamp_non_admin(self):
        with app.test_request_context():
            g.user = SimpleNamespace(is_admin=lambda: False)
            conf['MAX_TASK_GPU'] = 2
            self.assertEqual(check_resource_gpu('20'), '2')        # gpu>=MAX>=src
            self.assertEqual(check_resource_gpu('20', '1'), '2')   # gpu>=MAX>=src(1)
            self.assertEqual(check_resource_gpu('20', '3'), '3')   # gpu>=src>=MAX → src
            self.assertEqual(check_resource_gpu('1'), '1')         # 未超限透传
            self.assertEqual(check_resource_gpu('0'), '0')
            self.assertEqual(check_resource_gpu('1', '3'), '1')    # gpu<=src → gpu（首分支）
            self.assertEqual(check_resource_gpu('20(V100)'), '2(V100)')  # 收敛保留卡型

    def test_admin_passthrough(self):
        with app.test_request_context():
            g.user = SimpleNamespace(is_admin=lambda: True)
            self.assertEqual(check_resource_gpu('20'), '20')


if __name__ == '__main__':
    unittest.main()
