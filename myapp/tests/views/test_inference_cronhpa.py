"""M3 定时伸缩容：cronhpa JSON schema 校验 + hpa 互斥 + beat 任务 task.cronhpa

cronhpa 格式: [{"start":"08:00","end":"20:00","replicas":3}]，支持跨天区间(如 20:00~08:00)。
替换旧表单 Regexp('^[0-9~:,]$')(该字符集拒绝 JSON 的 {}[]" 字符)。
运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_inference_cronhpa.py'
"""
import os
import sys
import json
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder, db
from myapp.views.view_inferenceserving import InferenceService_ModelView_base
from myapp.views.inference_serving_mixin import parse_cronhpa, cronhpa_replicas_at, validate_inference_scaling

DUAL_RULES = [
    {"start": "08:00", "end": "20:00", "replicas": 3},
    {"start": "20:00", "end": "08:00", "replicas": 1},
]


class TestCronhpaSchema(unittest.TestCase):
    def test_parse_valid_dual_rules(self):
        rules = parse_cronhpa(json.dumps(DUAL_RULES))
        self.assertEqual(rules[0]['replicas'], 3)
        self.assertEqual(rules[1]['start'], '20:00')

    def test_parse_json_chars_accepted(self):
        """JSON 必需字符 {}[]" 曾被旧 Regexp('^[0-9~:,]$') 拒绝，新校验必须放行"""
        rules = parse_cronhpa('[{"start":"08:00","end":"20:00","replicas":3}]')
        self.assertEqual(len(rules), 1)

    def test_parse_empty(self):
        self.assertEqual(parse_cronhpa(''), [])
        self.assertEqual(parse_cronhpa(None), [])

    def test_parse_rejects_invalid_json(self):
        with self.assertRaises(ValueError):
            parse_cronhpa('9~21:1,21~9:0')  # 旧格式：非 JSON，必须显式拒绝

    def test_parse_rejects_non_array(self):
        with self.assertRaises(ValueError):
            parse_cronhpa('{"start":"08:00"}')

    def test_parse_rejects_missing_key(self):
        with self.assertRaises(ValueError):
            parse_cronhpa('[{"start":"08:00","replicas":3}]')

    def test_parse_rejects_bad_time(self):
        with self.assertRaises(ValueError):
            parse_cronhpa('[{"start":"8点","end":"20:00","replicas":3}]')
        with self.assertRaises(ValueError):
            parse_cronhpa('[{"start":"25:00","end":"20:00","replicas":3}]')

    def test_parse_rejects_bad_replicas(self):
        with self.assertRaises(ValueError):
            parse_cronhpa('[{"start":"08:00","end":"20:00","replicas":-1}]')
        with self.assertRaises(ValueError):
            parse_cronhpa('[{"start":"08:00","end":"20:00","replicas":"3"}]')


class TestCronhpaReplicasAt(unittest.TestCase):
    rules = parse_cronhpa(json.dumps(DUAL_RULES))

    def test_daytime_hits_first(self):
        self.assertEqual(cronhpa_replicas_at('09:00', self.rules), 3)

    def test_evening_hits_cross_day(self):
        self.assertEqual(cronhpa_replicas_at('21:00', self.rules), 1)

    def test_early_morning_hits_cross_day(self):
        """02:00 落在 20:00~08:00 跨天区间内"""
        self.assertEqual(cronhpa_replicas_at('02:00', self.rules), 1)

    def test_boundary_start_inclusive(self):
        self.assertEqual(cronhpa_replicas_at('08:00', self.rules), 3)
        self.assertEqual(cronhpa_replicas_at('20:00', self.rules), 1)

    def test_no_hit_returns_none(self):
        rules = parse_cronhpa('[{"start":"08:00","end":"09:00","replicas":2}]')
        self.assertIsNone(cronhpa_replicas_at('12:00', rules))
        self.assertIsNone(cronhpa_replicas_at('12:00', []))


class TestHpaCronhpaMutex(unittest.TestCase):
    def _item(self, hpa='', cronhpa=''):
        return SimpleNamespace(hpa=hpa, cronhpa=cronhpa, service_type='serving', resource_gpu='0')

    def test_both_configured_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            validate_inference_scaling(self._item(hpa='cpu:50%', cronhpa=json.dumps(DUAL_RULES)))
        self.assertIn('互斥', str(ctx.exception))

    def test_only_hpa_ok(self):
        validate_inference_scaling(self._item(hpa='cpu:50%'))

    def test_only_cronhpa_ok(self):
        validate_inference_scaling(self._item(cronhpa=json.dumps(DUAL_RULES)))

    def test_both_empty_ok(self):
        validate_inference_scaling(self._item())

    def test_invalid_cronhpa_rejected(self):
        with self.assertRaises(ValueError):
            validate_inference_scaling(self._item(cronhpa='9~21:1'))


class TestFormAndBeat(unittest.TestCase):
    def test_form_regexp_removed(self):
        """旧 Regexp('^[0-9~:,]$') 必须已从 cronhpa 表单字段移除(JSON 过不了该字符集)"""
        from wtforms.validators import Regexp
        field = InferenceService_ModelView_base.add_form_extra_fields['cronhpa']
        validators = field.kwargs.get('validators', [])
        self.assertFalse([v for v in validators if isinstance(v, Regexp) and '0-9~:,' in v.regex.pattern],
                         'cronhpa 表单仍保留拒绝 JSON 字符的 Regexp 校验')

    def test_beat_schedule_registered(self):
        from myapp.config import CeleryConfig
        entry = CeleryConfig.beat_schedule.get('task_cronhpa')
        self.assertIsNotNone(entry)
        self.assertEqual(entry['task'], 'task.cronhpa')

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_beat_scan_scales_matching_service(self, mock_k8s):
        """命中规则的运行中服务被 beat 按 cronhpa 调整副本数"""
        import datetime
        from myapp.views.inference_serving_mixin import cronhpa_scan
        now = datetime.datetime.now()
        start = (now - datetime.timedelta(minutes=1)).strftime('%H:%M')
        end = (now + datetime.timedelta(minutes=1)).strftime('%H:%M')
        cronhpa = json.dumps([{"start": start, "end": end, "replicas": 2}])
        svc = SimpleNamespace(
            id=1, name='zz-cron-svc', namespace='service', cronhpa=cronhpa,
            model_status='online',
            project=SimpleNamespace(service_namespace='service', cluster={'KUBECONFIG': ''}),
        )
        dbsession = mock.MagicMock()
        dbsession.query.return_value.filter.return_value.all.return_value = [svc]
        cronhpa_scan(dbsession, now.strftime('%H:%M'))
        k8s = mock_k8s.return_value
        self.assertTrue(k8s.scale_deployment.called)
        args, kwargs = k8s.scale_deployment.call_args
        self.assertEqual(kwargs.get('name', args[1] if len(args) > 1 else None), 'zz-cron-svc')
        self.assertEqual(kwargs.get('replicas', args[2] if len(args) > 2 else None), 2)

    @mock.patch('myapp.utils.py.py_k8s.K8s')
    def test_beat_scan_skips_no_hit_and_invalid(self, mock_k8s):
        """无命中区间不调整；cronhpa 非法的行记日志跳过，不中断扫描也不误调 scale"""
        from myapp.views.inference_serving_mixin import cronhpa_scan
        no_hit = SimpleNamespace(
            id=1, name='zz-nohit', namespace='service',
            cronhpa=json.dumps([{"start": "03:00", "end": "04:00", "replicas": 2}]),
            model_status='online',
            project=SimpleNamespace(service_namespace='service', cluster={'KUBECONFIG': ''}),
        )
        invalid = SimpleNamespace(
            id=2, name='zz-bad', namespace='service', cronhpa='not-json',
            model_status='online',
            project=SimpleNamespace(service_namespace='service', cluster={'KUBECONFIG': ''}),
        )
        dbsession = mock.MagicMock()
        dbsession.query.return_value.filter.return_value.all.return_value = [no_hit, invalid]
        cronhpa_scan(dbsession, '12:00')
        self.assertFalse(mock_k8s.return_value.scale_deployment.called)

    def test_beat_task_registered(self):
        """celery 任务本体注册为 task.cronhpa"""
        from myapp.tasks.schedules import cronhpa_adjust
        self.assertEqual(cronhpa_adjust.name, 'task.cronhpa')

if __name__ == '__main__':
    unittest.main()