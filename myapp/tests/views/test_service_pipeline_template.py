import os
import sys
import unittest
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_chat_prompt.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from flask import g
from myapp import app, appbuilder
from myapp.views.view_service_pipeline import Service_Pipeline_ModelView_Api


def _template_list(sp_id=None):
    view = next(v for v in appbuilder.baseviews if isinstance(v, Service_Pipeline_ModelView_Api))
    with app.test_request_context('/service_pipeline_modelview/api/template/list/'):
        g.user = SimpleNamespace(username='tester')
        ret = view.template_list(sp_id)
        return ret.get_json()


class TestServicePipelineTemplate(unittest.TestCase):
    def test_endpoint_group_and_template_names(self):
        data = _template_list()
        self.assertIn('endpoint', data['templte_list'])
        names = [t['template_name'] for t in data['templte_list']['endpoint']]
        self.assertIn('mq', names)
        self.assertIn('gateway', names)
        self.assertNotIn('kafka', names)
        self.assertEqual(data['template_group_order'][0], 'endpoint')

    def test_mq_keeps_kafka_params(self):
        data = _template_list()
        mq = next(t for t in data['templte_list']['endpoint'] if t['template_name'] == 'mq')
        params = set(mq['templte_ui_config']['shell'].keys())
        self.assertLessEqual({'topic', 'consumer_num', 'bootstrap_servers', 'group'}, params)

    def test_other_groups_untouched(self):
        data = _template_list()
        self.assertIn('逻辑节点', data['templte_list'])
        self.assertIn('功能节点', data['templte_list'])

    def test_parameterized_route_same_content(self):
        self.assertEqual(_template_list(), _template_list(sp_id='12345'))


if __name__ == '__main__':
    unittest.main()
