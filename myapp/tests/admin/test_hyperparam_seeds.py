"""hyperparameter-search-nni/ray 种子契约：参数名与脚本 argparse 一致（零依赖源码解析）。

运行：.venv/bin/python myapp/tests/admin/test_hyperparam_seeds.py
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SEEDS = os.path.join(ROOT, 'myapp', 'init', 'init-job-template.json')
KEYS = {'hyperparameter-search-nni': 'hyperparameter-search-nni',
        'hyperparameter-search-ray': 'hyperparameter-search-ray'}


def _script_args(script_path):
    source = open(script_path, encoding='utf-8').read()
    return set(re.findall(r"add_argument\('(--[a-zA-Z0-9_-]+)'", source))


class HyperparamSeedContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.load(open(SEEDS, encoding='utf-8'))

    def test_force_update_image_gitpath_command(self):
        for key, directory in KEYS.items():
            entry = self.data[key]
            self.assertTrue(entry.get('force_update'), '%s 缺 force_update' % key)
            self.assertEqual(entry['gitpath'], '/job-template/job/%s' % directory, key)
            # nni 已 tydic 化（c931882），ray 的 build.sh/种子仍推 ccr——断言按算子分支
            expect_reg = r'registry\.tydic\.com/cube-studio/%s:\d{8}' if directory == 'hyperparameter-search-nni' \
                else r'ccr\.ccs\.tencentyun\.com/cube-studio/%s:\d{8}'
            self.assertRegex(entry['image_name'], expect_reg % re.escape(directory))
            self.assertEqual(entry['job_template_command'], 'python3 launcher.py', key)
            self.assertIn('镜像需先执行 build.sh 构建推仓', entry['job_template_describe'], key)

    def test_arg_names_exist_in_launcher_argparse(self):
        for key, directory in KEYS.items():
            declared = _script_args(os.path.join(ROOT, 'job-template', 'job', directory, 'launcher.py'))
            schema = self.data[key]['job_template_args']['超参搜索']
            for arg in schema:
                self.assertIn(arg, declared, '%s 的参数 %s 不在 launcher argparse 中' % (key, arg))

    def test_no_dead_objective_params_registered(self):
        """官方预留死参数不注册（objective_goal/metric_name/additional_metric_names）。"""
        schema = self.data['hyperparameter-search-nni']['job_template_args']['超参搜索']
        for dead in ('--objective_goal', '--objective_metric_name', '--objective_additional_metric_names'):
            self.assertNotIn(dead, schema, '%s 是死参数，不应注册' % dead)


if __name__ == '__main__':
    unittest.main()
