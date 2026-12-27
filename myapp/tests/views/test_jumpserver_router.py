import os
import sys
import unittest
import importlib.util
from types import SimpleNamespace

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_view_node.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

# 从 install/kubernetes/jumpserver 加载路由层（部署产物，独立于 myapp 应用本体）
_BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_ROUTER_PATH = os.path.join(_BASE, 'install', 'kubernetes', 'jumpserver', 'router.py')
_spec = importlib.util.spec_from_file_location('jumpserver_router', _ROUTER_PATH)
router = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(router)

from myapp.utils.core import get_not_black_port


def _mk_row(name='demo-a1', uid=3, namespace='jupyter', expand='{"status":"online"}', owner='he'):
    return SimpleNamespace(name=name, id=uid, namespace=namespace,
                           expand=expand, created_by=SimpleNamespace(username=owner))


class TestParseUsername(unittest.TestCase):

    def test_parses_notebook_and_owner(self):
        self.assertEqual(router.parse_username('demo-a1-he'), ('demo-a1', 'he'))

    def test_notebook_name_with_dash_owner_is_last_segment(self):
        self.assertEqual(router.parse_username('my-notebook-x1-hum'), ('my-notebook-x1', 'hum'))

    def test_rejects_no_dash(self):
        self.assertIsNone(router.parse_username('justnotebook'))

    def test_rejects_bad_charset_and_edges(self):
        self.assertIsNone(router.parse_username('_demo-he'))
        self.assertIsNone(router.parse_username('Demo-he'))
        self.assertIsNone(router.parse_username('-demo-he'))
        self.assertIsNone(router.parse_username('demo-he-'))
        self.assertIsNone(router.parse_username(''))


class TestComputeSshPort(unittest.TestCase):

    def test_parity_with_core_get_not_black_port(self):
        # 跳板 SSH_PORT 与平台 reset_theia 的 meet_ports[1] 同口径
        for nb_id in (1, 3, 12):
            expr = '10000+10*ID'
            expected = get_not_black_port(int(eval(expr.replace('ID', str(nb_id)))))[1]
            self.assertEqual(router.compute_ssh_port(nb_id, port_expr=expr, black_ports=[10250]), expected)


class TestResolveRoute(unittest.TestCase):

    def test_legal_forward_hits(self):
        host, port = router.resolve_route('demo-a1-he', _mk_row(uid=3))
        self.assertEqual(host, 'demo-a1-external.jupyter.svc.cluster.local')
        self.assertEqual(port, router.compute_ssh_port(3, black_ports=[10250]))

    def test_non_owner_denied(self):
        row = _mk_row(owner='he')
        with self.assertRaises(router.JumpDenied) as cm:
            router.resolve_route('demo-a1-someoneelse', row)
        self.assertIn('非用户', str(cm.exception))

    def test_nonexistent_notebook_denied(self):
        with self.assertRaises(router.JumpDenied):
            router.resolve_route('ghost-a1-he', None)

    def test_wrong_row_name_denied(self):
        row = _mk_row(name='other-a1', owner='he')
        with self.assertRaises(router.JumpDenied):
            router.resolve_route('demo-a1-he', row)

    def test_deleted_notebook_denied(self):
        # 删除后行不存在 → deny
        with self.assertRaises(router.JumpDenied) as cm:
            router.resolve_route('gone-a1-he', None)
        self.assertIn('不存在或已删除', str(cm.exception))

    def test_offline_notebook_denied(self):
        row = _mk_row(expand='{"status":"offline"}')
        with self.assertRaises(router.JumpDenied) as cm:
            router.resolve_route('demo-a1-he', row)
        self.assertIn('未运行', str(cm.exception))

    def test_created_by_none_denied_as_not_owned(self):
        row = _mk_row()
        row.created_by = None
        with self.assertRaises(router.JumpDenied):
            router.resolve_route('demo-a1-he', row)

    def test_dict_row_format_supported(self):
        row = {'name': 'demo-a1', 'id': 3, 'namespace': 'jupyter',
               'expand': '{"status":"online"}', 'username': 'he'}
        host, _ = router.resolve_route('demo-a1-he', row)
        self.assertTrue(host.startswith('demo-a1-external.'))


class TestBrokenExpandTolerant(unittest.TestCase):

    def test_bad_json_expand_is_treated_as_online(self):
        row = _mk_row(expand='not-json')
        host, _ = router.resolve_route('demo-a1-he', row)
        self.assertTrue(host.endswith('jupyter.svc.cluster.local'))


if __name__ == '__main__':
    unittest.main()