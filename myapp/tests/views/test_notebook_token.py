import os
import sys
import json
import unittest
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_node.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from unittest import mock
from myapp import app, conf
from myapp.models.model_notebook import Notebook
from myapp.views.view_notebook import Notebook_ModelView_Base
from myapp.utils import notebook_security as ns


def _mk_notebook(expand='{}'):
    n = Notebook()
    n.expand = expand
    return n


class TestEnsureJupyterToken(unittest.TestCase):

    def test_generates_token_into_expand_and_is_idempotent(self):
        nb = _mk_notebook('{}')
        token = ns.ensure_jupyter_token(nb)
        self.assertTrue(token)
        # 二次调用返回同一 token（幂等，不重复生成）
        self.assertEqual(ns.ensure_jupyter_token(nb), token)
        self.assertEqual(ns.ensure_jupyter_token(nb), token)

    def test_token_is_urlsafe(self):
        nb = _mk_notebook('{}')
        token = ns.ensure_jupyter_token(nb)
        # token_urlsafe 只含字母数字与 - _，可同时安全用于 shell env 与 URL query
        allowed = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_')
        self.assertTrue(set(token) <= allowed)
        self.assertGreaterEqual(len(token), 16)

    def test_legacy_notebook_without_token_field_gets_protected(self):
        # 存量 notebook 的 expand 无 jupyter_token 键：ensure 时补生成不崩
        nb = _mk_notebook('{"status":"online"}')
        token = ns.ensure_jupyter_token(nb)
        self.assertTrue(token)
        self.assertIn('jupyter_token', nb.expand)


class TestJupyterCommand(unittest.TestCase):

    def test_command_injects_ServerApp_token_env_and_removes_noauth(self):
        cmd = ns.jupyter_lab_command('pre ', '/mnt/humphery', '3000', '/notebook/jupyter/demo/')
        joined = ' '.join(cmd)
        # 启动命令带 token 环境变量注入
        self.assertIn('--ServerApp.token=$JUPYTER_TOKEN', joined)
        # 不再显式置空 token
        self.assertNotIn("NotebookApp.token=''", joined)

    def test_command_is_sh_with_expected_flags(self):
        cmd = ns.jupyter_lab_command('(init) ; ', '/mnt/a', '3001', '/nb/x/')
        self.assertEqual(cmd[0], 'sh')
        joined = ' '.join(cmd)
        self.assertIn('--ServerApp.disable_check_xsrf=True', joined)
        self.assertIn('--NotebookApp.allow_origin=\'*\'', joined)
        self.assertIn('--NotebookApp.base_url=/nb/x/', joined)
        self.assertIn('--port=3001', joined)


class TestAppendTokenParam(unittest.TestCase):

    def test_appends_question_token_to_plain_url(self):
        self.assertEqual(ns.append_token_param('/notebook/jupyter/demo/', 'tok1'),
                         '/notebook/jupyter/demo/?token=tok1')

    def test_appends_before_fragment(self):
        url = ns.append_token_param('/n/j/demo/lab?#/mnt/humphery', 'tok2')
        self.assertEqual(url, '/n/j/demo/lab?token=tok2#/mnt/humphery')

    def test_appends_ampersand_when_query_has_value(self):
        url = ns.append_token_param('/n/j/demo/tree?hello=1', 'tok3')
        self.assertEqual(url, '/n/j/demo/tree?hello=1&token=tok3')

    def test_empty_token_returns_url_unchanged(self):
        self.assertEqual(ns.append_token_param('/notebook/jupyter/demo/', ''), '/notebook/jupyter/demo/')


class TestNotebookModelToken(unittest.TestCase):

    def test_jupyter_token_property_reads_expand(self):
        nb = _mk_notebook('{"jupyter_token":"abc123"}')
        self.assertEqual(nb.jupyter_token, 'abc123')

    def test_jupyter_token_property_empty_without_token(self):
        nb = _mk_notebook('{"status":"online"}')
        self.assertEqual(nb.jupyter_token, '')


class TestResetTheiaInjection(unittest.TestCase):
    """reset_theia 下发链路：env 注入 JUPYTER_TOKEN、命令带 --ServerApp.token、NO_AUTH 移除。"""

    def _mk_notebook_obj(self, expand='{}'):
        nb = Notebook()
        nb.id = 1
        nb.name = 'humphery-test'
        nb.ide_type = 'jupyter'
        nb.expand = expand
        nb.resource_memory = '10G'
        nb.resource_cpu = '2'
        nb.resource_gpu = '0'
        nb.volume_mount = 'kubeflow-user-workspace(pvc):/mnt'
        nb.namespace = 'jupyter'
        nb.images = 'ccr.ccs.tencentyun.com/cube-studio/notebook:jupyter-ubuntu22.04-cpu-conda'
        nb.created_by = mock.Mock(username='humphery')
        nb.created_by.username = 'humphery'
        nb.project = mock.Mock()
        nb.project.cluster = {'NAME': 'dev', 'KUBECONFIG': '/tmp/kubeconfig', 'K8S_NETWORK_MODE': 'iptables'}
        nb.project.notebook_namespace = 'jupyter'
        nb.project.expand = '{}'
        nb.project.name = 'public'
        nb.project.node_selector = 'org=public'
        nb.node_selector = 'cpu=true;notebook=true'
        return nb

    def test_reset_theia_injects_token_env_and_command(self):
        nb = self._mk_notebook_obj()
        k8s = mock.Mock()
        k8s.get_one_crd.return_value = None
        k8s.create_crd.return_value = SimpleNamespace(name='vs')
        q = mock.Mock()
        q.filter.return_value.all.return_value = []
        with app.test_request_context('/'), \
             mock.patch('myapp.views.view_notebook.K8s', return_value=k8s), \
             mock.patch('myapp.views.view_notebook.db.session.query', return_value=q), \
             mock.patch('myapp.views.view_notebook.g') as gm, \
             mock.patch.object(conf, 'get', side_effect=lambda k, d=None: {
                 'CLUSTERS': {'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/kc'}},
                 'NOTEBOOK_PORT': '10000+10*1',
                 'CRD_INFO': {'virtualservice': {'group': 'networking.istio.io', 'version': 'v1alpha3', 'plural': 'virtualservices'}},
                 'IMAGE_PULL_POLICY': 'Always',
                 'HUBSECRET': [],
                 'HOSTALIASES': '',
                 'JUPYTER_ACCOUNTS': '',
                 'ENABLE_EDGE_K8S': False,
             }.get(k, d)), \
             mock.patch('myapp.views.view_notebook.flash'):
            gm.user = SimpleNamespace(id=1, username='humphery')
            Notebook_ModelView_Base().reset_theia(nb)
        # expand 已补生成 token（存量 notebook 兼容）
        self.assertIn('jupyter_token', nb.expand)
        token = json.loads(nb.expand)['jupyter_token']
        # pod env 注入 JUPYTER_TOKEN，且不再有 NO_AUTH
        env = k8s.create_debug_pod.call_args.kwargs['env']
        self.assertEqual(env.get('JUPYTER_TOKEN'), token)
        self.assertNotIn('NO_AUTH', env)
        # 启动命令带 --ServerApp.token=$JUPYTER_TOKEN
        cmd = ' '.join(k8s.create_debug_pod.call_args.kwargs['command'])
        self.assertIn('--ServerApp.token=$JUPYTER_TOKEN', cmd)
        self.assertNotIn("NotebookApp.token=''", cmd)


if __name__ == '__main__':
    unittest.main()