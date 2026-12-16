import json
import os
import shutil
import tempfile
import unittest

import pandas as pd

import launcher

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
ML_LABEL_CSV = os.path.join(REPO_ROOT, 'myapp', 'example', 'pipeline', 'sklearn', 'ml-label.csv')


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ml_process_search_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.csv = os.path.join(self.tmp, 'train.csv')
        pd.read_csv(ML_LABEL_CSV).head(200).to_csv(self.csv, index=False)

    def test_search_grid_writes_best_params(self):
        model_path = os.path.join(self.tmp, 'model.joblib')
        metrics_path = os.path.join(self.tmp, 'metrics.json')
        code = launcher.main([
            '--algorithm', 'random_forest', '--mode', 'search',
            '--train_data', self.csv, '--label', 'y',
            '--param_grid', '{"model__n_estimators": [10, 20]}',
            '--model_path', model_path, '--metrics_path', metrics_path,
        ])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(model_path))
        metrics = json.load(open(metrics_path))
        self.assertIn('best_params', metrics)
        self.assertIn('best_score', metrics)
        self.assertIn(metrics['best_params']['model__n_estimators'], [10, 20])
        self.assertTrue(isinstance(metrics['best_score'], float))

    def test_search_requires_param_grid(self):
        code = launcher.main([
            '--algorithm', 'random_forest', '--mode', 'search',
            '--train_data', self.csv, '--label', 'y', '--model_path', os.path.join(self.tmp, 'm.joblib'),
        ])
        self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
