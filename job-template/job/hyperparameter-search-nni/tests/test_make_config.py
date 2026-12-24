"""S3 hyperparameter-search-nni 配置生成测试（make_config 纯逻辑）。

运行：cd job-template && PYTHONPATH=job/hyperparameter-search-nni ../.venv/bin/python -m unittest discover -s job/hyperparameter-search-nni/tests
"""
import unittest
from types import SimpleNamespace

import launcher


def _args(**kw):
    base = dict(
        workdir='/mnt/admin/pipeline/example/nni',
        command='python demo.py',
        parameters='{"lr": {"_type": "choice", "_value": [0.001, 0.01]}}',
        parallel_trial_count='3',
        max_trial_count='12',
        max_exec_duration='86400',
        objective_type='maximize',
        algorithm_name='Random',
        algorithm_setting='',
    )
    base.update(kw)
    return SimpleNamespace(**base)


class MakeConfigTest(unittest.TestCase):
    def test_search_space_and_trials(self):
        cfg = launcher.make_config(_args(), {})
        self.assertEqual(cfg['searchSpace'], {'lr': {'_type': 'choice', '_value': [0.001, 0.01]}})
        self.assertEqual(cfg['trialConcurrency'], 3)
        self.assertEqual(cfg['maxTrialNumber'], 12)
        self.assertEqual(cfg['trialCommand'], 'python demo.py')
        self.assertEqual(cfg['trialCodeDirectory'], '/mnt/admin/pipeline/example/nni')

    def test_duration_seconds_suffix(self):
        cfg = launcher.make_config(_args(max_exec_duration='3600'), {})
        self.assertEqual(cfg['maxExperimentDuration'], '3600s')

    def test_gpu_number_parsed_before_parenthesis(self):
        cfg = launcher.make_config(_args(), {'KFJ_TASK_RESOURCE_GPU': '1(显存)'})
        self.assertEqual(cfg['trialGpuNumber'], 1)
        self.assertTrue(cfg['trainingService']['useActiveGpu'])

    def test_gpu_absent_or_zero_disables_active_gpu(self):
        for env in ({}, {'KFJ_TASK_RESOURCE_GPU': ''}, {'KFJ_TASK_RESOURCE_GPU': '0'}):
            cfg = launcher.make_config(_args(), env)
            self.assertEqual(cfg['trialGpuNumber'], 0, env)
            self.assertFalse(cfg['trainingService']['useActiveGpu'], env)
            self.assertEqual(cfg['trainingService']['platform'], 'local')

    def test_tuner_and_algorithm_setting_merged(self):
        cfg = launcher.make_config(_args(algorithm_name='TPE',
                                         algorithm_setting='{"tpe_args": {"n_startup_jobs": 5}}'), {})
        self.assertEqual(cfg['tuner']['name'], 'TPE')
        self.assertEqual(cfg['tuner']['classArgs']['optimize_mode'], 'maximize')
        self.assertEqual(cfg['tuner']['classArgs']['tpe_args'], {'n_startup_jobs': 5})

    def test_invalid_parameters_rejected(self):
        with self.assertRaisesRegex(ValueError, 'parameters'):
            launcher.make_config(_args(parameters='not-json'), {})

    def test_invalid_algorithm_setting_rejected(self):
        with self.assertRaisesRegex(ValueError, 'algorithm_setting'):
            launcher.make_config(_args(algorithm_setting='{oops'), {})


if __name__ == '__main__':
    unittest.main()
