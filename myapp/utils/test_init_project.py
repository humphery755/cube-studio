import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, 'init_project.py')
SEED_PATH = os.path.join(os.path.dirname(HERE), 'init', 'init-project.json')


def load_module():
    spec = importlib.util.spec_from_file_location('init_project', MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InitProjectTest(unittest.TestCase):
    def test_real_seed_normalizes(self):
        mod = load_module()
        with open(SEED_PATH, encoding='utf-8') as f:
            entries = json.load(f)
        result = mod.normalize_project_entries(entries)
        self.assertEqual(len(result), 16)
        orgs = [e for e in result if e['type'] == 'org']
        groups = [e for e in result if e['type'] == 'job-template']
        self.assertEqual(len(orgs), 5)
        self.assertEqual(len(groups), 11)
        self.assertEqual(orgs[0]['name'], '推荐中心')
        self.assertEqual(groups[0]['name'], '基础命令')
        self.assertEqual(groups[0]['expand'], {'index': 1})

    def test_json_string_entries_supported(self):
        mod = load_module()
        entry = json.dumps({'type': 'org', 'name': 'X', 'describe': 'd', 'expand': {}})
        result = mod.normalize_project_entries([entry])
        self.assertEqual(result[0]['name'], 'X')

    def test_missing_name_raises(self):
        mod = load_module()
        with self.assertRaises(ValueError):
            mod.normalize_project_entries([{'type': 'org', 'describe': 'd'}])

    def test_unknown_type_raises(self):
        mod = load_module()
        with self.assertRaises(ValueError):
            mod.normalize_project_entries([{'type': 'team', 'name': 'X'}])

    def test_missing_expand_defaults_to_empty(self):
        mod = load_module()
        result = mod.normalize_project_entries([{'type': 'model', 'name': 'M'}])
        self.assertEqual(result[0]['expand'], {})
        self.assertEqual(result[0]['describe'], '')


if __name__ == '__main__':
    unittest.main()
