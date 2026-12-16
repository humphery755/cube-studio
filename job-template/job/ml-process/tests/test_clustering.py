import json
import os
import shutil
import tempfile
import unittest

import joblib
import pandas as pd

import launcher

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
ML_LABEL_CSV = os.path.join(REPO_ROOT, 'myapp', 'example', 'pipeline', 'sklearn', 'ml-label.csv')


class ClusteringTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ml_process_clustering_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.csv = os.path.join(self.tmp, 'data.csv')
        pd.read_csv(ML_LABEL_CSV).head(200).to_csv(self.csv, index=False)

    def test_train_kmeans_metrics_silhouette(self):
        model_path = os.path.join(self.tmp, 'kmeans.joblib')
        metrics_path = os.path.join(self.tmp, 'metrics.json')
        code = launcher.main([
            '--algorithm', 'kmeans', '--mode', 'train',
            '--train_data', self.csv, '--model_path', model_path, '--metrics_path', metrics_path,
        ])
        self.assertEqual(code, 0)
        metrics = json.load(open(metrics_path))
        self.assertIn('silhouette', metrics)
        self.assertIn('inertia', metrics)
        bundle = joblib.load(model_path)
        self.assertEqual(bundle['task_type'], 'clustering')
        self.assertIsNone(bundle['label'])
        self.assertEqual(len(bundle['pipeline'].named_steps['model'].labels_), 200)

    def test_predict_kmeans_assigns_clusters(self):
        model_path = os.path.join(self.tmp, 'kmeans.joblib')
        self.assertEqual(launcher.main([
            '--algorithm', 'kmeans', '--mode', 'train', '--train_data', self.csv, '--model_path', model_path,
        ]), 0)
        output = os.path.join(self.tmp, 'predict.csv')
        code = launcher.main([
            '--algorithm', 'kmeans', '--mode', 'predict',
            '--model_path', model_path, '--test_data', self.csv, '--output', output,
        ])
        self.assertEqual(code, 0)
        result = pd.read_csv(output)
        self.assertIn('prediction', result.columns)
        self.assertEqual(len(result), 200)


if __name__ == '__main__':
    unittest.main()
