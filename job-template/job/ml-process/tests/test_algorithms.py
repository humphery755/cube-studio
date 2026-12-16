import json
import os
import shutil
import tempfile
import unittest

import pandas as pd

import launcher
from algorithms import ALGORITHMS

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
ML_LABEL_CSV = os.path.join(REPO_ROOT, 'myapp', 'example', 'pipeline', 'sklearn', 'ml-label.csv')

# README L53-2 宣称集 + 种子已有项（注册名 = 种子键名转下划线）
SUPERVISED_ALGORITHMS = {
    'adaboost': 'classification',
    'bayesian': 'classification',
    'decision_tree': 'classification',
    'gbdt': 'classification',
    'knn': 'classification',
    'lightgbm': 'classification',
    'lr': 'classification',
    'random_forest': 'classification',
    'random_forest_regression': 'regression',
    'lda': 'classification',
    'catboost': 'classification',
}


class AlgorithmsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ml_process_algorithms_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.train_csv = os.path.join(self.tmp, 'train.csv')
        pd.read_csv(ML_LABEL_CSV).head(300).to_csv(self.train_csv, index=False)

    def test_registry_contains_core_algorithms(self):
        for name in ('lr', 'decision_tree'):
            self.assertIn(name, ALGORITHMS)
            spec = ALGORITHMS[name]
            self.assertEqual(spec.task_type, 'classification')
            self.assertTrue(callable(spec.factory))

    def test_registry_task_types(self):
        for name, task_type in SUPERVISED_ALGORITHMS.items():
            self.assertIn(name, ALGORITHMS, '未注册算法 %s' % name)
            self.assertEqual(ALGORITHMS[name].task_type, task_type, name)
            self.assertTrue(callable(ALGORITHMS[name].factory), name)

    def test_all_registered_algorithms_train_and_evaluate(self):
        import math
        for name, task_type in SUPERVISED_ALGORITHMS.items():
            label = 'duration' if task_type == 'regression' else 'y'
            model_path = os.path.join(self.tmp, '%s.joblib' % name)
            metrics_path = os.path.join(self.tmp, '%s.json' % name)
            code = launcher.main([
                '--algorithm', name, '--mode', 'train',
                '--train_data', self.train_csv, '--label', label, '--test_size', '0.2',
                '--model_path', model_path, '--metrics_path', metrics_path,
            ])
            self.assertEqual(code, 0, '算法 %s 训练失败' % name)
            self.assertTrue(os.path.exists(model_path), name)
            metrics = json.load(open(metrics_path))
            key = 'accuracy' if task_type == 'classification' else 'r2'
            self.assertIn(key, metrics, name)
            self.assertTrue(math.isfinite(metrics[key]), name)


if __name__ == '__main__':
    unittest.main()
