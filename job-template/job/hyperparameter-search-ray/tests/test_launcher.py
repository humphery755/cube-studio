"""S3 hyperparameter-search-ray 测试：搜索空间解析/trial 执行/三件产出。

运行：cd job-template && PYTHONPATH=job/hyperparameter-search-ray ../.venv/bin/python -m unittest discover -s job/hyperparameter-search-ray/tests
"""
import csv
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import launcher


def _fake_tune():
    return SimpleNamespace(
        grid_search=lambda v: ('grid', v),
        choice=lambda v: ('choice', v),
        uniform=lambda a, b: ('uniform', a, b),
        report=mock.Mock(),
    )


class ParseParamsTest(unittest.TestCase):
    def test_search_space_forms_parsed(self):
        tune = _fake_tune()
        params = launcher.parse_params(
            '{"max_depth": tune.grid_search([3,4]),"lr": tune.uniform(0.001,0.1)}', tune)
        self.assertEqual(params['max_depth'], ('grid', [3, 4]))
        self.assertEqual(params['lr'], ('uniform', 0.001, 0.1))

    def test_empty_gives_empty_space(self):
        self.assertEqual(launcher.parse_params('', _fake_tune()), {})

    def test_invalid_string_rejected(self):
        with self.assertRaisesRegex(ValueError, 'params'):
            launcher.parse_params('{oops', _fake_tune())

    def test_non_whitelisted_construct_rejected(self):
        with self.assertRaisesRegex(ValueError, 'params'):
            launcher.parse_params('{"x": tune.evil_fn([1])}', _fake_tune())

    def test_arbitrary_code_rejected(self):
        with self.assertRaisesRegex(ValueError, 'params'):
            launcher.parse_params("__import__('os').system('echo hi')", _fake_tune())


class TrialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ctx(self, **kw):
        base = dict(workdir=self.tmp, command='python train.py', outfile='val_result.json',
                    metric='test_auc', tune=_fake_tune())
        base.update(kw)
        return SimpleNamespace(**base)

    def test_argv_appends_each_hyperparam(self):
        argv = launcher.build_trial_argv('python train.py --data /d', {'max_depth': 5, 'lr': 0.01})
        self.assertEqual(argv, ['python', 'train.py', '--data', '/d', '--max_depth', '5', '--lr', '0.01'])

    def test_trial_runs_without_shell(self):
        outfile = os.path.join(self.tmp, 'val_result.json')
        with open(outfile, 'w') as f:
            json.dump({'test_auc': 0.9}, f)
        ctx = self._ctx()
        with mock.patch.object(launcher.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=0)
            launcher.run_trial({'max_depth': 3}, ctx)
        self.assertFalse(m_run.call_args.kwargs.get('shell', False))
        self.assertEqual(m_run.call_args.kwargs.get('cwd'), self.tmp)
        self.assertEqual(m_run.call_args.args[0][:2], ['python', 'train.py'])

    def test_missing_outfile_raises(self):
        ctx = self._ctx()
        with mock.patch.object(launcher.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=0)
            with self.assertRaisesRegex(RuntimeError, 'outfile'):
                launcher.run_trial({'max_depth': 3}, ctx)

    def test_outfile_copied_per_trial_and_reported(self):
        outfile = os.path.join(self.tmp, 'val_result.json')
        with open(outfile, 'w') as f:
            json.dump({'test_auc': 0.93}, f)
        ctx = self._ctx()
        with mock.patch.object(launcher.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=0)
            launcher.run_trial({'max_depth': 3}, ctx)
        copies = [p for p in os.listdir(self.tmp) if p.startswith('val_result_') and p.endswith('.json')]
        self.assertEqual(len(copies), 1, copies)
        ctx.tune.report.assert_called_once_with({'test_auc': 0.93})

    def test_metric_key_missing_raises(self):
        outfile = os.path.join(self.tmp, 'val_result.json')
        with open(outfile, 'w') as f:
            json.dump({'other': 1}, f)
        ctx = self._ctx()
        with mock.patch.object(launcher.subprocess, 'run') as m_run:
            m_run.return_value = SimpleNamespace(returncode=0)
            with self.assertRaisesRegex(RuntimeError, 'test_auc'):
                launcher.run_trial({'max_depth': 3}, ctx)


class OutputsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _analysis(self):
        import pandas as pd
        df = pd.DataFrame([
            {'config/max_depth': 3, 'config/lr': 0.01, 'test_auc': 0.91},
            {'config/max_depth': 5, 'config/lr': 0.1, 'test_auc': 0.95},
        ])
        return SimpleNamespace(results_df=df)

    def _ctx(self):
        return SimpleNamespace(result_save_path=os.path.join(self.tmp, 'automl_result.csv'),
                              metric='test_auc', mode='max',
                              metric_path=os.path.join(self.tmp, 'metric.json'))

    def test_csv_best_and_metric_json(self):
        ctx = self._ctx()
        launcher.write_outputs(self._analysis(), ctx)
        with open(ctx.result_save_path, encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        self.assertIn('config/max_depth', rows[0])
        self.assertIn('test_auc', rows[0])

        best_path = os.path.join(self.tmp, 'automl_result_best.json')
        best = json.load(open(best_path, encoding='utf-8'))
        self.assertEqual(best['config']['max_depth'], 5)
        self.assertEqual(best['test_auc'], 0.95)

        option = json.load(open(ctx.metric_path, encoding='utf-8'))
        self.assertEqual(option['metric_type'], 'echart-parallel')
        self.assertEqual(option['file_path'], ctx.result_save_path)

    def test_nan_values_sanitized_in_outputs(self):
        import pandas as pd
        df = pd.DataFrame([{'config/max_depth': 3, 'test_auc': float('nan')},
                           {'config/max_depth': 5, 'test_auc': 0.9}])
        ctx = self._ctx()
        launcher.write_outputs(SimpleNamespace(results_df=df), ctx)
        for path in (ctx.metric_path, os.path.join(self.tmp, 'automl_result_best.json')):
            raw = open(path, encoding='utf-8').read()
            self.assertNotIn('NaN', raw, path)

    def test_all_nan_metric_raises(self):
        import pandas as pd
        df = pd.DataFrame([{'config/max_depth': 3, 'test_auc': float('nan')}])
        with self.assertRaisesRegex(ValueError, 'NaN'):
            launcher.write_outputs(SimpleNamespace(results_df=df), self._ctx())

    def test_empty_results_raise(self):
        import pandas as pd
        with self.assertRaisesRegex(ValueError, '结果'):
            launcher.write_outputs(SimpleNamespace(results_df=pd.DataFrame()), self._ctx())


if __name__ == '__main__':
    unittest.main()
