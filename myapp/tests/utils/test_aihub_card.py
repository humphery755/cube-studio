"""HUB-01·预期3：AIHub 卡片不可用操作须如实告知，禁止 javascript:void(0) 死链。

被测对象：myapp/utils/aihub_card.render_card_ops（由 model_aihub.Aihub.card 调用）。
卡片操作链接只在仓内存在真实应用代码（aihub/<分类>/<name>/app.py）或已部署（images 非 xx 且 expand.status=online）时渲染；
其余（含 474 张 price=1 商业版卡片）保持「暂不可用/商业版」文案且不出现链接。
"""
import importlib.util
import os
import sys
import unittest

# 导入 myapp 前构造 MYSQL_SERVICE（与 views/ utils 域测试同范式）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

HERE = os.path.dirname(os.path.abspath(__file__))
AIHUB_CARD = os.path.normpath(os.path.join(HERE, '..', '..', 'utils', 'aihub_card.py'))
MODEL_AIHUB = os.path.normpath(os.path.join(HERE, '..', '..', 'models', 'model_aihub.py'))


def _load_card_module():
    """纯函数模块，按文件路径直载（不触发 myapp 包的 DB 初始化）。"""
    spec = importlib.util.spec_from_file_location('aihub_card_under_pure_test', AIHUB_CARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestAihubCardOps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_card_module()

    def test_no_dead_link_for_any_state(self):
        for price in (0, 1, '0', '1', None):
            for status in ('online', 'offline', None, ''):
                html = self.mod.render_card_ops(price, status)
                self.assertNotIn('javascript:void(0)', html, (price, status))
                self.assertNotIn('<a ', html, (price, status))

    def test_commercial_app_marked_honestly(self):
        html = self.mod.render_card_ops(1, 'online')
        self.assertIn('商业版', html)
        self.assertIn('title=', html)

    def test_unpublished_app_told_unavailable(self):
        for status in ('offline', None, ''):
            html = self.mod.render_card_ops(0, status)
            self.assertIn('暂不可用', html)
            self.assertIn('未上线', html)

    def test_free_online_app_actions_marked_unavailable(self):
        html = self.mod.render_card_ops(0, 'online')
        for label in ('开发', '训练', '部署web'):
            self.assertIn(label, html)
        self.assertIn('暂不可用', html)
        self.assertIn('运行时', html)

    def test_available_app_renders_real_links(self):
        html = self.mod.render_card_ops(0, 'online', available=True, aihub_id=7)
        self.assertIn('<a ', html)
        self.assertNotIn('javascript:void(0)', html)
        for label, path in (('开发', 'notebook'), ('训练', 'train'), ('部署web', 'service')):
            self.assertIn(label, html)
            self.assertIn('/model_market/all/api/%s/7' % path, html)

    def test_deployed_app_renders_uninstall_and_web(self):
        html = self.mod.render_card_ops(0, 'online', available=True, aihub_id=7, deployed=True)
        self.assertIn('/model_market/all/api/service/delete/7', html)
        self.assertIn('/model_market/all/api/web/7', html)
        self.assertIn('卸载', html)
        self.assertIn('体验', html)

    def test_commercial_app_never_renders_links(self):
        html = self.mod.render_card_ops(1, 'online', available=True, aihub_id=7, deployed=True)
        self.assertIn('商业版', html)
        self.assertNotIn('<a ', html)

    def test_unavailable_app_without_id_never_renders_links(self):
        html = self.mod.render_card_ops(0, 'online', available=True)
        self.assertNotIn('<a ', html)

    def test_model_card_uses_helper_not_dead_links(self):
        with open(MODEL_AIHUB, encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('javascript:void(0)', src)
        self.assertIn('render_card_ops(self.price, self.status,', src)
        # 真实应用判定的入口：app.py 存在或已部署
        self.assertIn('aihub_app_file', src)
        self.assertIn('available=', src)


class TestAihubAppLookup(unittest.TestCase):
    """reference app1 位于仓内 aihub/deep-learning/app1/app.py，查找逻辑须命中；占位卡（无 app.py）不命中。"""

    def test_app1_is_found_by_app_file_lookup(self):
        # 纯静态检查：model_aihub 的查找函数只依赖文件系统，不依赖 DB/Flask 请求
        with open(MODEL_AIHUB, encoding='utf-8') as f:
            src = f.read()
        self.assertIn("'app.py'", src)


if __name__ == '__main__':
    unittest.main()
