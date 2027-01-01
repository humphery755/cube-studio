"""WP-J3 Agent 配置（chat-plugin）工具调用循环测试：mock LLM 响应 + 内置工具分发 + 显式报错。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_chat_agent.py'
"""
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import conf
from myapp.utils import chat_agent
from myapp.utils.chat_agent import (
    AgentConfigError, AgentLLMError, AgentMaxStepsError, AgentNotConfigured, AgentToolError,
    resolve_llm, resolve_tools, run_agent,
)


def _chat(service_config=None, knowledge=''):
    if service_config is None:
        service_config = {
            'llm_url': 'http://llm.local/v1/',
            'llm_tokens': ['tok-1'],
            'llm_data': {'model': 'test-model'},
        }
    return SimpleNamespace(name='demo', id=1, service_config=json.dumps(service_config),
                           knowledge=knowledge, prompt='{{query}}')


def _plugin(tools=None, chat=None, enabled=True, system_prompt='你是测试助手'):
    return SimpleNamespace(
        id=1, name='agent-test', enabled=enabled, system_prompt=system_prompt,
        tools=json.dumps(tools if tools is not None else []),
        chat=chat if chat is not None else _chat())


class ResolveTest(unittest.TestCase):
    def test_resolve_llm_reuses_chat_service_config(self):
        url, headers, model, llm_data, options = resolve_llm(_plugin())
        self.assertEqual(url, 'http://llm.local/v1/chat/completions')
        self.assertEqual(headers['Authorization'], 'Bearer tok-1')
        self.assertEqual(model, 'test-model')
        self.assertEqual(llm_data, {'model': 'test-model'})
        self.assertEqual(options, {})

    def test_unbound_chat_raises_not_configured(self):
        with self.assertRaises(AgentNotConfigured):
            resolve_llm(SimpleNamespace(name='a', chat=None))

    def test_unconfigured_llm_raises_explicit(self):
        saved_url = conf.get('CHATGPT_CHAT_URL', None)
        saved_args = conf.get('CHATGPT_ARGS', None)
        conf.pop('CHATGPT_CHAT_URL', None)
        conf.pop('CHATGPT_ARGS', None)
        try:
            plugin = _plugin(chat=_chat(service_config={'llm_data': {'model': 'm'}}))
            with self.assertRaises(AgentNotConfigured) as ctx:
                resolve_llm(plugin)
            self.assertIn('未配置 LLM', str(ctx.exception))
        finally:
            if saved_url is not None:
                conf['CHATGPT_CHAT_URL'] = saved_url
            if saved_args is not None:
                conf['CHATGPT_ARGS'] = saved_args

    def test_missing_model_raises_explicit(self):
        plugin = _plugin(chat=_chat(service_config={'llm_url': 'http://llm.local/v1/'}))
        with self.assertRaises(AgentNotConfigured) as ctx:
            resolve_llm(plugin)
        self.assertIn('模型名称', str(ctx.exception))

    def test_tools_resolution_string_and_dict(self):
        plugin = _plugin(tools=['knowledge_recall', {'name': 'http', 'config': {'allowed_hosts': ['a']}}])
        resolved = resolve_tools(plugin)
        self.assertEqual(set(resolved), {'knowledge_recall', 'http'})
        schema, config = resolved['http']
        self.assertEqual(schema['function']['name'], 'http')
        self.assertEqual(config, {'allowed_hosts': ['a']})

    def test_unknown_tool_raises_config_error(self):
        with self.assertRaises(AgentConfigError) as ctx:
            resolve_tools(_plugin(tools=['not_exists']))
        self.assertIn('未知工具', str(ctx.exception))

    def test_duplicate_tool_raises_config_error(self):
        with self.assertRaises(AgentConfigError):
            resolve_tools(_plugin(tools=['http', 'http']))

    def test_invalid_tools_json_raises(self):
        plugin = _plugin()
        plugin.tools = '{bad json'
        with self.assertRaises(AgentConfigError):
            resolve_tools(plugin)


class AgentLoopTest(unittest.TestCase):
    def _http_plugin(self):
        return _plugin(tools=[{'name': 'http',
                               'config': {'url': 'http://api.example.com/data',
                                          'allowed_hosts': ['api.example.com']}}])

    def test_tool_call_loop_returns_final_answer(self):
        plugin = self._http_plugin()
        first = {'role': 'assistant', 'content': '',
                 'tool_calls': [{'id': 'call_1', 'type': 'function',
                                 'function': {'name': 'http',
                                              'arguments': json.dumps({'method': 'GET'})}}]}
        second = {'role': 'assistant', 'content': '最终答案'}
        http_resp = mock.Mock(status_code=200, text='tool-result-data')
        http_resp.raise_for_status.return_value = None
        with mock.patch.object(chat_agent, 'call_llm', side_effect=[first, second]) as llm, \
                mock.patch.object(chat_agent.requests, 'get', return_value=http_resp) as get:
            answer = run_agent(plugin, '查询接口')
        self.assertEqual(answer, '最终答案')
        self.assertEqual(llm.call_count, 2)
        get.assert_called_once()
        self.assertEqual(get.call_args[0][0], 'http://api.example.com/data')
        first_data = llm.call_args_list[0][0][2]
        self.assertEqual(first_data['model'], 'test-model')
        self.assertFalse(first_data['stream'])
        self.assertEqual(first_data['tool_choice'], 'auto')
        self.assertEqual(first_data['tools'][0]['function']['name'], 'http')
        self.assertEqual(first_data['messages'][0], {'role': 'system', 'content': '你是测试助手'})
        self.assertEqual(first_data['messages'][1], {'role': 'user', 'content': '查询接口'})
        second_data = llm.call_args_list[1][0][2]
        tool_msg = [m for m in second_data['messages'] if m['role'] == 'tool'][0]
        self.assertEqual(tool_msg['tool_call_id'], 'call_1')
        self.assertIn('tool-result-data', tool_msg['content'])
        self.assertEqual(llm.call_args_list[0][0][0], 'http://llm.local/v1/chat/completions')

    def test_unenabled_tool_from_llm_raises(self):
        plugin = _plugin(tools=[])
        bad = {'role': 'assistant', 'content': '',
               'tool_calls': [{'id': 'call_1', 'type': 'function',
                               'function': {'name': 'http', 'arguments': '{}'}}]}
        with mock.patch.object(chat_agent, 'call_llm', return_value=bad):
            with self.assertRaises(AgentConfigError):
                run_agent(plugin, 'x')

    def test_invalid_tool_arguments_raises_tool_error(self):
        plugin = self._http_plugin()
        bad = {'role': 'assistant', 'content': '',
               'tool_calls': [{'id': 'call_1', 'type': 'function',
                               'function': {'name': 'http', 'arguments': '{bad'}}]}
        with mock.patch.object(chat_agent, 'call_llm', return_value=bad):
            with self.assertRaises(AgentToolError):
                run_agent(plugin, 'x')

    def test_max_steps_exceeded_raises(self):
        plugin = self._http_plugin()
        loop_resp = {'role': 'assistant', 'content': '',
                     'tool_calls': [{'id': 'call_1', 'type': 'function',
                                     'function': {'name': 'http', 'arguments': '{}'}}]}
        http_resp = mock.Mock(status_code=200, text='ok')
        http_resp.raise_for_status.return_value = None
        with mock.patch.object(chat_agent, 'call_llm', return_value=loop_resp), \
                mock.patch.object(chat_agent.requests, 'get', return_value=http_resp):
            with self.assertRaises(AgentMaxStepsError):
                run_agent(plugin, 'x', max_steps=2)

    def test_disabled_agent_raises(self):
        with self.assertRaises(AgentConfigError):
            run_agent(_plugin(enabled=False), 'x')

    def test_empty_message_raises(self):
        with self.assertRaises(AgentConfigError):
            run_agent(_plugin(), '   ')

    def test_call_llm_error_handling(self):
        resp = mock.Mock(status_code=500, text='boom')
        with mock.patch.object(chat_agent.requests, 'post', return_value=resp):
            with self.assertRaises(AgentLLMError):
                chat_agent.call_llm('http://llm', {}, {})
        resp = mock.Mock(status_code=200)
        resp.json.side_effect = ValueError('not json')
        with mock.patch.object(chat_agent.requests, 'post', return_value=resp):
            with self.assertRaises(AgentLLMError):
                chat_agent.call_llm('http://llm', {}, {})
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {'choices': []}
        with mock.patch.object(chat_agent.requests, 'post', return_value=resp):
            with self.assertRaises(AgentLLMError):
                chat_agent.call_llm('http://llm', {}, {})
        with mock.patch.object(chat_agent.requests, 'post',
                               side_effect=chat_agent.requests.ConnectionError('refused')):
            with self.assertRaises(AgentLLMError):
                chat_agent.call_llm('http://llm', {}, {})


class BuiltinToolsTest(unittest.TestCase):
    def test_knowledge_recall_plain_text_and_missing(self):
        ctx = {'chat': _chat(knowledge='先验文本内容')}
        out = chat_agent._tool_knowledge_recall({'query': '问题'}, {}, ctx)
        self.assertEqual(out, '先验文本内容')
        with self.assertRaises(AgentToolError):
            chat_agent._tool_knowledge_recall({'query': '问题'}, {}, {'chat': _chat(knowledge='')})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_knowledge_recall({'query': '问题'}, {}, {'chat': _chat(knowledge='{}')})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_knowledge_recall({}, {}, ctx)

    def test_knowledge_recall_posts_recall_url_and_raises_on_error(self):
        chat = _chat(knowledge=json.dumps({'recall_url': 'http://recall/api'}))
        resp = mock.Mock(status_code=200)
        resp.raise_for_status.return_value = None
        resp.json.return_value = {'result': [{'context': '片段1'}, {'context': '片段2'}]}
        with mock.patch.object(chat_agent.requests, 'post', return_value=resp) as post:
            out = chat_agent._tool_knowledge_recall({'query': '问题'}, {}, {'chat': chat})
        self.assertEqual(out, '片段1\n\n片段2')
        self.assertEqual(post.call_args[0][0], 'http://recall/api')
        self.assertEqual(post.call_args[1]['json']['question'], '问题')
        self.assertEqual(post.call_args[1]['json']['knowledge_base_id'], 'demo')
        with mock.patch.object(chat_agent.requests, 'post',
                               side_effect=chat_agent.requests.ConnectionError('down')):
            with self.assertRaises(AgentToolError):
                chat_agent._tool_knowledge_recall({'query': '问题'}, {}, {'chat': chat})

    def test_aihub_call_maps_payload(self):
        resp = mock.Mock(status_code=200)
        resp.raise_for_status.return_value = None
        resp.json.return_value = {'status': 0, 'result': [{'text': 'r'}]}
        with mock.patch.object(chat_agent.requests, 'post', return_value=resp) as post:
            out = chat_agent._tool_aihub_call(
                {'prompt': 'hello'},
                {'url': 'http://aihub/app/', 'data': {'prompt': '$text'}, 'headers': {'X': '1'}},
                {})
        self.assertEqual(out, {'status': 0, 'result': [{'text': 'r'}]})
        self.assertEqual(post.call_args[0][0], 'http://aihub/app/')
        self.assertEqual(post.call_args[1]['json'], {'prompt': 'hello'})
        self.assertEqual(post.call_args[1]['headers'], {'X': '1'})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_aihub_call({'prompt': 'hi'}, {}, {})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_aihub_call({}, {'url': 'http://aihub/app/'}, {})

    def test_sqllab_query_requires_engine_and_sql(self):
        with self.assertRaises(AgentToolError):
            chat_agent._tool_sqllab_query({}, {}, {})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_sqllab_query({'sql': 'select 1'}, {}, {})

    def test_http_tool_enforces_allowed_hosts(self):
        with self.assertRaises(AgentToolError):
            chat_agent._tool_http({'url': 'http://evil.example.com/x'},
                                  {'allowed_hosts': ['api.example.com']}, {})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_http({'url': 'http://other.example.com/x'},
                                  {'url': 'http://api.example.com/data'}, {})
        resp = mock.Mock(status_code=200, text='body')
        resp.raise_for_status.return_value = None
        with mock.patch.object(chat_agent.requests, 'post', return_value=resp) as post:
            out = chat_agent._tool_http(
                {'method': 'POST', 'url': 'http://api.example.com/data', 'body': {'a': 1}},
                {'allowed_hosts': ['api.example.com']}, {})
        self.assertEqual(out, {'status_code': 200, 'body': 'body'})
        self.assertEqual(post.call_args[1]['json'], {'a': 1})
        with self.assertRaises(AgentToolError):
            chat_agent._tool_http({'url': 'ftp://api.example.com/x'},
                                  {'allowed_hosts': ['api.example.com']}, {})


if __name__ == '__main__':
    unittest.main()
