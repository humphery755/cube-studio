"""算子注册表守卫：47 个算子可枚举、分组计数、与平台 UI 模板 key 一一对应。"""
import os
import re
import sys
import unittest

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app')
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from operators import OPERATOR_GROUPS, OPERATOR_REGISTRY, get_operator  # noqa: E402

EXPECTED_GROUPS = {
    'ingest': 8, 'row_ops': 7, 'col_ops': 7, 'agg_join': 6, 'window_ops': 4,
    'feature': 4, 'ml': 4, 'control': 3, 'platform': 2, 'result': 1, 'custom': 1,
}


class RegistryTest(unittest.TestCase):
    def test_registry_has_47_operators(self):
        self.assertEqual(len(OPERATOR_REGISTRY), 47)
        self.assertEqual(len(set(OPERATOR_REGISTRY.keys())), 47)

    def test_group_counts_sum_to_47(self):
        total = 0
        for group, count in EXPECTED_GROUPS.items():
            keys = OPERATOR_GROUPS[group]
            self.assertEqual(len(keys), count, '分组 %s 数量不符' % group)
            for key in keys:
                self.assertIn(key, OPERATOR_REGISTRY, '分组 %s 的 %s 未注册' % (group, key))
            total += len(keys)
        self.assertEqual(total, 47)
        group_keys = [key for keys in OPERATOR_GROUPS.values() for key in keys]
        self.assertEqual(sorted(group_keys), sorted(OPERATOR_REGISTRY.keys()))

    def test_all_operators_callable(self):
        for key, func in OPERATOR_REGISTRY.items():
            self.assertTrue(callable(func), '算子 %s 不是可调用对象' % key)

    def test_unknown_operator_raises_explicit_message(self):
        with self.assertRaisesRegex(ValueError, '未知算子: no_such_operator'):
            get_operator('no_such_operator')

    def test_platform_view_templates_match_registry(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                 '..', '..', '..'))
        view_path = os.path.join(repo_root, 'myapp', 'views', 'view_etl_pipeline_data_analysis.py')
        with open(view_path, encoding='utf-8') as handle:
            source = handle.read()
        view_keys = re.findall(r"'key': '([a-z_]+)', 'group': '([a-z_]+)'", source)
        self.assertEqual(len(view_keys), 47)
        self.assertEqual(sorted(key for key, _ in view_keys), sorted(OPERATOR_REGISTRY.keys()))
        for key, group in view_keys:
            self.assertIn(key, OPERATOR_GROUPS[group], '视图模板分组与注册表不一致: %s/%s' % (key, group))


if __name__ == '__main__':
    unittest.main()
