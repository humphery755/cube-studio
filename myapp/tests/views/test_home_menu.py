import os
import re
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
    def test_enabled_inner_route_menus_have_frontend_page(self):
        # innerRoute 菜单靠 name 对齐 routerConfig.tsx 的 innerDynamicRouterConfig key；
        # 对不上时 formatRoute 回退到 ADUGTemplate，请求 `${url}_info` 得到空白页
        router_config = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            'frontend', 'src', 'routerConfig.tsx')
        with open(router_config, encoding='utf-8') as f:
            source = f.read()
        inner_keys = set(re.findall(r"key: '([^']+)'", source))

        def leaves(entries):
            for entry in entries:
                if entry.get('children'):
                    yield from leaves(entry['children'])
                else:
                    yield entry

        enabled = [e for e in leaves(_menu())
                   if e.get('menu_type') == 'innerRoute' and not e.get('disable')]
        self.assertTrue(enabled)
        for item in enabled:
            self.assertIn(item['name'], inner_keys, '%s（%s）在 routerConfig.tsx 没有对应页面' % (item['name'], item.get('title')))

    def test_navbar_right_link_is_relative(self):
        # 顶栏入口必须用站内相对路径：后端 host 在 dev 下与前端不同源，绝对地址会 404（BUG-016）
        view = next(v for v in appbuilder.baseviews if isinstance(v, Myapp))
        with app.test_request_context('/myapp/navbar_right', base_url='http://backend.example.com:8085'):
            ret = view.navbar_right()
            data = ret.get_json() if hasattr(ret, 'get_json') else ret
        self.assertTrue(data)
        aihub = data[0]['link']
        self.assertEqual(aihub, '/frontend/ai_hub/model_market/model_visual')

    def test_label_platform(self):
        item = _find(_menu(), 'label_platform')
        self.assertIsNotNone(item)
        self.assertEqual(item['menu_type'], 'iframe')
        self.assertEqual(item['url'], '/labelstudio/')
        # LS 纳管后菜单启用（2026-12-29 Authentik 统一认证）
        self.assertFalse(item.get('disable'))
        # 入口可用性由接入状态端点如实告知（BUG-015），不靠空白 iframe
        self.assertEqual(item.get('check_api'), '/myapp/label_platform/status')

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
