"""标注平台（Label Studio）接入状态测试（BUG-015）：配置驱动可用性 + 服务健康探测。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_label_platform_status.py'
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp.utils import label_platform


class LabelPlatformStatusTest(unittest.TestCase):
    def _status(self, url='', host='', probe=None):
        conf = {'LABEL_STUDIO_URL': url, 'LABEL_STUDIO_HOST': host}
        with mock.patch.object(label_platform, 'conf', conf):
            if probe is not None:
                with mock.patch.object(label_platform.requests, 'get', probe):
                    return label_platform.label_platform_status()
            return label_platform.label_platform_status()

    def test_entry_not_configured_reports_not_integrated(self):
        st = self._status()
        self.assertFalse(st['available'])
        self.assertIn('未接入', st['reason'])
        self.assertEqual(st['entry_url'], '')

    def test_entry_configured_and_service_healthy_is_available(self):
        probe = mock.Mock(return_value=mock.Mock(status_code=200))
        st = self._status(url='/labelstudio/', host='http://ls.local:8080/', probe=probe)
        self.assertTrue(st['available'])
        self.assertEqual(st['entry_url'], '/labelstudio/')
        self.assertEqual(st['reason'], '')
        probe.assert_called_once_with('http://ls.local:8080/health', timeout=3)

    def test_service_unreachable_reports_reason(self):
        probe = mock.Mock(side_effect=label_platform.requests.ConnectionError('connection refused'))
        st = self._status(url='/labelstudio/', host='http://ls.local:8080', probe=probe)
        self.assertFalse(st['available'])
        self.assertIn('不可达', st['reason'])
        self.assertIn('http://ls.local:8080', st['reason'])

    def test_service_health_non_200_reports_reason(self):
        probe = mock.Mock(return_value=mock.Mock(status_code=503))
        st = self._status(url='/labelstudio/', host='http://ls.local:8080', probe=probe)
        self.assertFalse(st['available'])
        self.assertIn('503', st['reason'])

    def test_entry_configured_without_service_url_is_available(self):
        st = self._status(url='/labelstudio/')
        self.assertTrue(st['available'])


if __name__ == '__main__':
    unittest.main()
