"""WP-J3 Agent 配置（chat-plugin）视图与模型测试：CRUD 配置校验 + invoke 端点 + 表 schema。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_chat_plugin_view.py'
"""
import json
import os
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder, db
from myapp.models.model_chat import Chat
from myapp.models.model_chat_plugin import ChatPlugin
from myapp.utils import chat_agent
from myapp.views import view_chat_plugin
from myapp.views.view_chat_plugin import Chat_Plugin_View_Api


def _find_view():
    return next(v for v in appbuilder.baseviews if isinstance(v, Chat_Plugin_View_Api))


class ChatPluginViewTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        db.metadata.create_all(bind=db.engine, tables=[ChatPlugin.__table__])
        cls.view = _find_view()
        chat_row = db.session.query(Chat).order_by(Chat.id).first()
        if chat_row is None:
            raise RuntimeError('dev 库缺少 chat 场景数据，无法运行 Agent 配置测试')
        cls.chat_id = chat_row.id
        cls.created_ids = []

    @classmethod
    def tearDownClass(cls):
        if cls.created_ids:
            db.session.query(ChatPlugin).filter(ChatPlugin.id.in_(cls.created_ids)).delete(
                synchronize_session=False)
            db.session.commit()

    def _make_plugin(self, tools='[]', enabled=True):
        name = 'agent-test-%s' % uuid.uuid4().hex[:8]
        row = ChatPlugin(name=name, describe='测试 Agent', chat_id=self.chat_id,
                         system_prompt='你是助手', tools=tools, enabled=enabled, expand='{}')
        db.session.add(row)
        db.session.commit()
        self.created_ids.append(row.id)
        return row.id, name

    def _call(self, method_name, path='/chat_plugin_modelview/api/', method='POST',
              json_body=None, **kwargs):
        with app.test_request_context(path, method=method, json=json_body):
            resp = getattr(self.view, method_name)(**kwargs)
            return resp.status_code, resp.get_json()

    def test_routes_and_columns_registered(self):
        rules = {r.rule for r in app.url_map.iter_rules()}
        self.assertIn('/chat_plugin_modelview/api/', rules)
        self.assertIn('/chat_plugin_modelview/api/invoke/<int:plugin_id>', rules)
        for col in ('name', 'describe', 'chat_id', 'system_prompt', 'tools', 'enabled', 'expand'):
            self.assertIn(col, Chat_Plugin_View_Api.list_columns)
            self.assertIn(col, Chat_Plugin_View_Api.add_columns)

    def test_pre_add_normalizes_tools_and_chat_id(self):
        req = {'name': 'agent-ok', 'describe': 'd',
               'chat_id': str(self.chat_id), 'tools': json.dumps(['knowledge_recall']),
               'system_prompt': 'sp', 'enabled': 'true', 'expand': {'k': 1}}
        out = self.view.pre_add_req(req_json=req)
        self.assertEqual(out['name'], 'agent-ok')
        self.assertEqual(out['chat_id'], self.chat_id)
        self.assertEqual(out['tools'], '["knowledge_recall"]')
        self.assertEqual(out['expand'], '{"k": 1}')
        self.assertTrue(out['enabled'])

    def test_pre_add_rejects_unknown_tool_and_bad_json(self):
        with self.assertRaises(ValueError) as ctx:
            self.view.pre_add_req(req_json={'name': 'agent-x', 'tools': '["unknown_tool"]'})
        self.assertIn('未知工具', str(ctx.exception))
        with self.assertRaises(ValueError):
            self.view.pre_add_req(req_json={'name': 'agent-x', 'tools': '{bad'})
        with self.assertRaises(ValueError):
            self.view.pre_add_req(req_json={'name': 'agent-x', 'tools': '{}'})

    def test_pre_add_rejects_missing_chat_and_bad_name(self):
        with self.assertRaises(ValueError) as ctx:
            self.view.pre_add_req(req_json={'name': 'agent-x', 'chat_id': 99999999})
        self.assertIn('不存在', str(ctx.exception))
        with self.assertRaises(ValueError):
            self.view.pre_add_req(req_json={'name': '1bad name'})
        with self.assertRaises(ValueError):
            self.view.pre_add_req(req_json={'name': ''})

    def test_pre_update_only_validates_submitted_fields(self):
        out = self.view.pre_update_req(req_json={'describe': 'new'}, src_item=None)
        self.assertEqual(out, {'describe': 'new'})
        with self.assertRaises(ValueError):
            self.view.pre_update_req(req_json={'tools': '["nope"]'}, src_item=None)

    def test_model_persist_and_tools_list(self):
        plugin_id, name = self._make_plugin(tools='["knowledge_recall"]')
        row = db.session.query(ChatPlugin).filter_by(id=plugin_id).first()
        self.assertEqual(row.name, name)
        self.assertEqual(row.chat_id, self.chat_id)
        self.assertEqual(row.chat.id, self.chat_id)
        self.assertEqual(row.tools_list, ['knowledge_recall'])
        row.tools = '{"not": "list"}'
        with self.assertRaises(ValueError):
            _ = row.tools_list

    def test_invoke_success_calls_agent(self):
        plugin_id, _name = self._make_plugin()
        with mock.patch.object(chat_agent, 'run_agent', return_value='Agent 回复') as run:
            status, payload = self._call(
                'invoke', path='/chat_plugin_modelview/api/invoke/%d' % plugin_id,
                json_body={'query': '你好'}, plugin_id=plugin_id)
        self.assertEqual(status, 200)
        self.assertEqual(payload['status'], 0)
        self.assertEqual(payload['result'], {'text': 'Agent 回复'})
        self.assertEqual(run.call_args[0][1], '你好')
        self.assertEqual(run.call_args[1]['max_steps'], chat_agent.DEFAULT_MAX_STEPS)

    def test_invoke_missing_plugin_and_query(self):
        status, payload = self._call('invoke', path='/chat_plugin_modelview/api/invoke/99999999',
                                     json_body={'query': 'x'}, plugin_id=99999999)
        self.assertEqual(status, 404)
        self.assertEqual(payload['status'], 1)
        plugin_id, _name = self._make_plugin()
        status, payload = self._call('invoke', path='/chat_plugin_modelview/api/invoke/%d' % plugin_id,
                                     json_body={}, plugin_id=plugin_id)
        self.assertEqual(status, 400)
        self.assertIn('query', payload['message'])
        status, payload = self._call('invoke', path='/chat_plugin_modelview/api/invoke/%d' % plugin_id,
                                     json_body={'query': 'x', 'max_steps': 0}, plugin_id=plugin_id)
        self.assertEqual(status, 400)

    def test_invoke_maps_agent_error_codes(self):
        plugin_id, _name = self._make_plugin()
        cases = [
            (chat_agent.AgentNotConfigured('未配置 LLM'), 503),
            (chat_agent.AgentConfigError('配置错误'), 400),
            (chat_agent.AgentToolError('工具失败'), 400),
            (chat_agent.AgentLLMError('LLM 不可达'), 502),
        ]
        for exc, expected in cases:
            with mock.patch.object(chat_agent, 'run_agent', side_effect=exc):
                status, payload = self._call(
                    'invoke', path='/chat_plugin_modelview/api/invoke/%d' % plugin_id,
                    json_body={'query': 'x'}, plugin_id=plugin_id)
            self.assertEqual(status, expected, str(exc))
            self.assertEqual(payload['status'], 1)
            self.assertEqual(payload['message'], str(exc))


if __name__ == '__main__':
    unittest.main()
