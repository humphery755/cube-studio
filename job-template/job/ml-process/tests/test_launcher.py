import json
import os
import shutil
import tempfile
import unittest

import pandas as pd

import launcher

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
ML_LABEL_CSV = os.path.join(REPO_ROOT, 'myapp', 'example', 'pipeline', 'sklearn', 'ml-label.csv')


class LauncherTrainPredictTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ml_process_launcher_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # 样例拷进临时目录，保证 train/predict 路径独立
        self.train_csv = os.path.join(self.tmp, 'train.csv')
        pd.read_csv(ML_LABEL_CSV).head(300).to_csv(self.train_csv, index=False)
        self.model_path = os.path.join(self.tmp, 'model.joblib')
        self.metrics_path = os.path.join(self.tmp, 'metrics.json')

    def test_train_lr_writes_model_and_metrics(self):
        code = launcher.main([
            '--algorithm', 'lr', '--mode', 'train',
            '--train_data', self.train_csv, '--label', 'y', '--test_size', '0.2',
            '--model_path', self.model_path, '--metrics_path', self.metrics_path,
        ])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(self.model_path))
        metrics = json.load(open(self.metrics_path))
        self.assertIn('accuracy', metrics)
        self.assertIn('f1', metrics)
        self.assertGreater(metrics['accuracy'], 0.5)
        import math
        self.assertTrue(math.isfinite(metrics['f1']))

    def test_train_decision_tree_categorical_features(self):
        csv = os.path.join(self.tmp, 'cat.csv')
        pd.DataFrame({'color': ['r', 'g', 'b', 'r', 'g', 'b'] * 10,
                      'v': [1.0, 2.0, 3.0, 4.0, 5.0, 6.0] * 10,
                      'y': [0, 1, 0, 1, 0, 1] * 10}).to_csv(csv, index=False)
        code = launcher.main([
            '--algorithm', 'decision_tree', '--mode', 'train',
            '--train_data', csv, '--label', 'y', '--test_size', '0.2',
            '--model_path', self.model_path, '--metrics_path', self.metrics_path,
        ])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(self.model_path))

    def test_predict_writes_prediction_column(self):
        self.assertEqual(launcher.main([
            '--algorithm', 'lr', '--mode', 'train', '--train_data', self.train_csv,
            '--label', 'y', '--test_size', '0', '--model_path', self.model_path,
        ]), 0)
        output = os.path.join(self.tmp, 'predict.csv')
        code = launcher.main([
            '--algorithm', 'lr', '--mode', 'predict',
            '--model_path', self.model_path, '--test_data', self.train_csv, '--output', output,
        ])
        self.assertEqual(code, 0)
        result = pd.read_csv(output)
        self.assertIn('prediction', result.columns)
        self.assertEqual(len(result), 300)

    def test_evaluate_metrics_path(self):
        self.assertEqual(launcher.main([
            '--algorithm', 'lr', '--mode', 'train', '--train_data', self.train_csv,
            '--label', 'y', '--test_size', '0', '--model_path', self.model_path,
        ]), 0)
        code = launcher.main([
            '--algorithm', 'lr', '--mode', 'evaluate',
            '--model_path', self.model_path, '--test_data', self.train_csv,
            '--label', 'y', '--metrics_path', self.metrics_path,
        ])
        self.assertEqual(code, 0)
        metrics = json.load(open(self.metrics_path))
        self.assertIn('accuracy', metrics)

    def test_evaluate_without_algorithm_uses_bundle(self):
        # model-evaluation 模板只传 --mode evaluate（不带 --algorithm）：算法应从模型 bundle 读取
        self.assertEqual(launcher.main([
            '--algorithm', 'lr', '--mode', 'train', '--train_data', self.train_csv,
            '--label', 'y', '--test_size', '0', '--model_path', self.model_path,
        ]), 0)
        code = launcher.main([
            '--mode', 'evaluate',
            '--model_path', self.model_path, '--test_data', self.train_csv,
            '--label', 'y', '--metrics_path', self.metrics_path,
        ])
        self.assertEqual(code, 0)
        metrics = json.load(open(self.metrics_path))
        self.assertIn('accuracy', metrics)

    def test_train_without_algorithm_fails(self):
        code = launcher.main([
            '--mode', 'train', '--train_data', self.train_csv,
            '--label', 'y', '--model_path', self.model_path,
        ])
        self.assertNotEqual(code, 0)
        self.assertFalse(os.path.exists(self.model_path))

    def test_predict_with_string_labels_returns_original_labels(self):
        csv = os.path.join(self.tmp, 'strlabel.csv')
        pd.DataFrame({'v': [1.0, 2.0, 3.0, 4.0] * 25, 'y': ['yes', 'no'] * 50}).to_csv(csv, index=False)
        self.assertEqual(launcher.main([
            '--algorithm', 'lr', '--mode', 'train', '--train_data', csv, '--label', 'y',
            '--test_size', '0', '--model_path', self.model_path,
        ]), 0)
        output = os.path.join(self.tmp, 'pred.csv')
        self.assertEqual(launcher.main([
            '--algorithm', 'lr', '--mode', 'predict',
            '--model_path', self.model_path, '--test_data', csv, '--output', output,
        ]), 0)
        result = pd.read_csv(output)
        # 预测列必须是原始字符串标签，而不是 LabelEncoder 的编码整数
        self.assertTrue(set(result['prediction']) <= {'yes', 'no'}, set(result['prediction']))
        self.assertEqual(launcher.main([
            '--algorithm', 'lr', '--mode', 'evaluate',
            '--model_path', self.model_path, '--test_data', csv,
            '--label', 'y', '--metrics_path', self.metrics_path,
        ]), 0)
        metrics = json.load(open(self.metrics_path))
        self.assertIn('accuracy', metrics)

    def test_missing_label_for_supervised_raises(self):
        code = launcher.main([
            '--algorithm', 'lr', '--mode', 'train', '--train_data', self.train_csv,
            '--model_path', self.model_path,
        ])
        self.assertEqual(code, 1)

    def test_unknown_algorithm_raises(self):
        code = launcher.main([
            '--algorithm', 'nope', '--mode', 'train', '--train_data', self.train_csv,
            '--label', 'y', '--model_path', self.model_path,
        ])
        self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
