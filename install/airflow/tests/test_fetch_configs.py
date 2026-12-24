"""DAG 工厂 fetch_configs 容错测试：平台不可达是外部依赖的业务降级（空集+日志），不抛异常。

运行：PYTHONPATH=install/airflow .venv/bin/python -m unittest discover -s install/airflow/tests
（宿主机无 airflow 包，测试先 stub 掉工厂的三处 airflow import 再加载模块）
"""
import os
import sys
import unittest
from unittest import mock
from unittest.mock import MagicMock

AIRFLOW_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'install', 'airflow')
sys.path.insert(0, AIRFLOW_DIR)

# 工厂顶层 import airflow 三件套；单测环境无 airflow 包，stub 成可 import 的空模块
for name in ('airflow', 'airflow.operators', 'airflow.operators.bash',
             'airflow.sensors', 'airflow.sensors.external_task'):
    sys.modules.setdefault(name, MagicMock())

import requests
import cube_studio_dag_factory


def _session_mock(post_resp=None, post_exc=None, get_resp=None, get_exc=None):
    session = MagicMock()
    if post_exc:
        session.post.side_effect = post_exc
    else:
        session.post.return_value = post_resp or MagicMock(status_code=302)
    if get_exc:
        session.get.side_effect = get_exc
    else:
        ok = MagicMock()
        ok.raise_for_status.return_value = None
        ok.json.return_value = [{'some': 'config'}]
        session.get.return_value = get_resp or ok
    return session


class FetchConfigsFaultTolerance(unittest.TestCase):
    def setUp(self):
        # 强制注入 CUBE_STUDIO_API，防止宿主机无该变量时 fetch_configs 在网络层前早退（假绿）
        env = mock.patch.dict(os.environ, {'CUBE_STUDIO_API': 'http://host:8080'})
        env.start()
        self.addCleanup(env.stop)

    def test_login_connection_error_returns_empty(self):
        """宿主机后端未起（Connection refused）→ 空集，不抛。"""
        with mock.patch.object(requests, 'Session', return_value=_session_mock(
                post_exc=requests.ConnectionError('refused'))):
            self.assertEqual(cube_studio_dag_factory.fetch_configs(), [])

    def test_configs_get_timeout_returns_empty(self):
        """configs 拉取超时 → 空集，不抛。"""
        with mock.patch.object(requests, 'Session', return_value=_session_mock(
                get_exc=requests.Timeout('timed out'))):
            self.assertEqual(cube_studio_dag_factory.fetch_configs(), [])

    def test_configs_get_http_error_returns_empty(self):
        """configs 返回 5xx（raise_for_status 抛）→ 空集，不抛。"""
        bad = MagicMock(status_code=500)
        bad.raise_for_status.side_effect = requests.HTTPError('500')
        with mock.patch.object(requests, 'Session', return_value=_session_mock(
                get_resp=bad)):
            self.assertEqual(cube_studio_dag_factory.fetch_configs(), [])

    def test_login_refused_page_returns_empty(self):
        """登录页 200 回显（凭据错误）→ 空集（既有行为回归锚）。"""
        page = MagicMock(status_code=200)
        with mock.patch.object(requests, 'Session', return_value=_session_mock(
                post_resp=page)):
            self.assertEqual(cube_studio_dag_factory.fetch_configs(), [])

    def test_happy_path_returns_configs(self):
        """登录 302 + configs 200 → 原样返回配置列表。"""
        with mock.patch.object(requests, 'Session', return_value=_session_mock()):
            self.assertEqual(cube_studio_dag_factory.fetch_configs(), [{'some': 'config'}])


if __name__ == '__main__':
    unittest.main()
