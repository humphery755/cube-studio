"""DOC-17 LLM 预标注代理后端测试：ML backend 三路由协议与显式错误语义。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -p test_label_studio_proxy.py'
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app
from myapp.views import label_studio_proxy

LABEL_CONFIG = '''<View>
  <Text name="text" value="$text"/>
  <Choices name="sentiment" toName="text" required="true">
    <Choice value="正面"/>
    <Choice value="负面"/>
  </Choices>
</View>'''


def _llm_resp(content):
    resp = mock.Mock()
    resp.status_code = 200
    resp.json.return_value = {'choices': [{'message': {'content': content}}]}
    return resp


class ParseLabelConfigTest(unittest.TestCase):
    def test_choices_control_parsed(self):
        from_name, to_name, choices = label_studio_proxy.parse_label_config(LABEL_CONFIG)
        self.assertEqual((from_name, to_name, choices), ('sentiment', 'text', ['正面', '负面']))

    def test_missing_choices_raises(self):
        with self.assertRaises(ValueError):
            label_studio_proxy.parse_label_config('<View><Text name="t" value="$t"/></View>')


class ProxyRoutesTest(unittest.TestCase):
    def setUp(self):
        app.config.update(LLM_BASE_URL='http://llm', LLM_API_KEY='k', LLM_MODEL='m')
        self.client = app.test_client()

    def tearDown(self):
        # missing_config 用例已删 LLM_BASE_URL，容错弹出避免重复删除
        for key in ('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL'):
            app.config.pop(key, None)

    def test_health_stub(self):
        resp = self.client.get('/proxy/labelstudio/text/llm/health')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {'status': 'UP'})

    def test_setup_stub(self):
        resp = self.client.post('/proxy/labelstudio/text/llm/setup', json={})
        self.assertEqual(resp.status_code, 200)

    def test_predict_maps_llm_choice(self):
        body = {'tasks': [{'data': {'text': '好产品'}}], 'label_config': LABEL_CONFIG}
        with mock.patch.object(label_studio_proxy.requests, 'post', return_value=_llm_resp('正面')):
            resp = self.client.post('/proxy/labelstudio/text/llm/predict', json=body)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data[0]['result'][0]['from_name'], 'sentiment')
        self.assertEqual(data[0]['result'][0]['to_name'], 'text')
        self.assertEqual(data[0]['result'][0]['type'], 'choices')
        self.assertEqual(data[0]['result'][0]['value']['choices'], ['正面'])

    def test_predict_invalid_llm_output_empty_result(self):
        body = {'tasks': [{'data': {'text': 'x'}}], 'label_config': LABEL_CONFIG}
        with mock.patch.object(label_studio_proxy.requests, 'post', return_value=_llm_resp('不知所云')):
            resp = self.client.post('/proxy/labelstudio/text/llm/predict', json=body)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()[0]['result'], [])

    def test_predict_field_missing_empty_result(self):
        body = {'tasks': [{'data': {'other': 'x'}}], 'label_config': LABEL_CONFIG}
        with mock.patch.object(label_studio_proxy.requests, 'post') as post:
            resp = self.client.post('/proxy/labelstudio/text/llm/predict', json=body)
        post.assert_not_called()
        self.assertEqual(resp.get_json()[0]['result'], [])

    def test_predict_llm_unreachable_5xx(self):
        import requests as _r
        body = {'tasks': [{'data': {'text': 'x'}}], 'label_config': LABEL_CONFIG}
        with mock.patch.object(label_studio_proxy.requests, 'post',
                               side_effect=_r.ConnectionError('refused')):
            resp = self.client.post('/proxy/labelstudio/text/llm/predict', json=body)
        self.assertGreaterEqual(resp.status_code, 500)
        self.assertIn('LLM', resp.get_data(as_text=True))

    def test_predict_missing_llm_config_500(self):
        # _llm_conf 有环境变量回退：须同时清 config 与进程环境，否则回退到
        # .env.local 的真实 LLM 配置（本用例会打到真实 LLM 返回 401→502）
        del app.config['LLM_BASE_URL']
        env_backup = {k: os.environ.pop(k) for k in ('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL') if k in os.environ}
        try:
            body = {'tasks': [{'data': {'text': 'x'}}], 'label_config': LABEL_CONFIG}
            resp = self.client.post('/proxy/labelstudio/text/llm/predict', json=body)
            self.assertEqual(resp.status_code, 500)
            self.assertIn('LLM', resp.get_data(as_text=True))
        finally:
            os.environ.update(env_backup)

    def test_route_registered(self):
        # views/__init__.py 漏 import 则路由整组 404（注册链路铁律）
        resp = self.client.get('/proxy/labelstudio/text/llm/health')
        self.assertNotEqual(resp.status_code, 404)


if __name__ == '__main__':
    unittest.main()
