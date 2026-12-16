import json
import os
import shutil
import tempfile
import unittest

import pandas as pd

import launcher

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
ML_LABEL_CSV = os.path.join(REPO_ROOT, 'myapp', 'example', 'pipeline', 'sklearn', 'ml-label.csv')


class TimeseriesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ml_process_timeseries_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        df = pd.read_csv(ML_LABEL_CSV)
        self.train_csv = os.path.join(self.tmp, 'train.csv')
        self.test_csv = os.path.join(self.tmp, 'test.csv')
        df.head(150).to_csv(self.train_csv, index=False)
        df.tail(40).to_csv(self.test_csv, index=False)
        self.model_path = os.path.join(self.tmp, 'model.joblib')
        self.metrics_path = os.path.join(self.tmp, 'metrics.json')

    def test_arima_forecast_and_metrics(self):
        code = launcher.main([
            '--algorithm', 'arima', '--mode', 'train', '--order', '1,1,1',
            '--train_data', self.train_csv, '--label', 'euribor3m',
            '--model_path', self.model_path, '--metrics_path', self.metrics_path,
        ])
        self.assertEqual(code, 0)
        metrics = json.load(open(self.metrics_path))
        self.assertIn('mae', metrics)
        self.assertIn('rmse', metrics)

        eval_code = launcher.main([
            '--algorithm', 'arima', '--mode', 'evaluate',
            '--model_path', self.model_path, '--test_data', self.test_csv,
            '--label', 'euribor3m', '--metrics_path', self.metrics_path,
        ])
        self.assertEqual(eval_code, 0)
        eval_metrics = json.load(open(self.metrics_path))
        self.assertIn('mae', eval_metrics)
        self.assertTrue(eval_metrics['mae'] >= 0)

    def test_ar_lags(self):
        code = launcher.main([
            '--algorithm', 'ar', '--mode', 'train', '--lags', '5',
            '--train_data', self.train_csv, '--label', 'euribor3m', '--model_path', self.model_path,
        ])
        self.assertEqual(code, 0)

    def test_timeseries_requires_label_column(self):
        code = launcher.main([
            '--algorithm', 'arima', '--mode', 'train', '--order', '1,1,1',
            '--train_data', self.train_csv, '--model_path', self.model_path,
        ])
        self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
