import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 test_chat_prompt.py 同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, appbuilder
from myapp.views.home import Myapp


def _menu():
    # FAB 4.3.7：视图实例挂在 appbuilder.baseviews（列表）
    view = next(v for v in appbuilder.baseviews if isinstance(v, Myapp))
    with app.test_request_context('/myapp/menu'):
        ret = view.menu()
        return ret.get_json() if hasattr(ret, 'get_json') else ret


def _find(entries, name):
    """菜单为三层结构（组→子分组→叶子），递归按 name 找条目。"""
    for entry in entries:
        if entry.get('name') == name:
            return entry
        found = _find(entry.get('children', []), name)
        if found is not None:
            return found
    return None


class TestHomeMenu(unittest.TestCase):
    def test_label_platform(self):
        item = _find(_menu(), 'label_platform')
        self.assertIsNotNone(item)
        self.assertEqual(item['menu_type'], 'iframe')
        self.assertEqual(item['url'], '/labelstudio/')
        # LS 纳管后菜单启用（2026-12-29 Authentik 统一认证）
        self.assertFalse(item.get('disable'))

    def test_model_all(self):
        menu = _menu()
        market = _find(menu, 'model_market')
        self.assertIsNotNone(market)
        first = market['children'][0]
        self.assertEqual(first['name'], 'model_all')
        self.assertEqual(first['menu_type'], 'api')
        self.assertEqual(first['url'], '/model_market/all/api/')
        self.assertNotIn('disable', first)


if __name__ == '__main__':
    unittest.main()
