"""automl 算子（FLAML）单测：场景校验、参数解析、真实 FLAML 训练（依赖缺失 skip）、FastAPI 服务。"""
import importlib.util
import json
import os
import pickle
import shutil
import sys
import tempfile
import unittest
from unittest import mock

JOB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if JOB_DIR not in sys.path:
    sys.path.insert(0, JOB_DIR)

import launcher

try:
    import flaml  # noqa: F401
    HAS_FLAML = True
except ImportError:
    HAS_FLAML = False


def _write_csv(path, rows=None):
    rows = rows or [
        'x1,x2,label',
        '0.0,0.1,0', '0.1,0.0,0', '0.9,0.8,1', '1.0,0.9,1', '0.05,0.0,0', '0.95,1.0,1',
    ]
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(rows) + '\n')
    return path


class LauncherHelperTest(unittest.TestCase):

    def test_unknown_scene_raises(self):
        with self.assertRaises(ValueError):
            launcher.scene_task('no_such_scene')

    def test_scene_task_mapping(self):
        self.assertEqual(launcher.scene_task('tabular_classification'), 'classification')
        self.assertEqual(launcher.scene_task('tabular_regression'), 'regression')

    def test_parse_estimator_list(self):
        self.assertEqual(launcher.parse_estimator_list('lgbm, rf ,'), ['lgbm', 'rf'])
        self.assertIsNone(launcher.parse_estimator_list(''))

    def test_validate_dataset_requires_label_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = _write_csv(os.path.join(tmp, 'd.csv'))
            with self.assertRaises(ValueError):
                launcher.load_dataset(csv_path, 'no_such_column')
            df = launcher.load_dataset(csv_path, 'label')
            self.assertEqual(len(df), 6)

    def test_validate_dataset_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            launcher.load_dataset('/no/such/file.csv', 'label')


@unittest.skipUnless(HAS_FLAML, '未安装 flaml（pip install "flaml[automl]"），跳过真实训练用例')
class FlamlTrainTest(unittest.TestCase):

    def test_train_saves_model_and_metrics(self):
        tmp = tempfile.mkdtemp(prefix='automl_train_')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        csv_path = _write_csv(os.path.join(tmp, 'train.csv'))
        model_dir = os.path.join(tmp, 'model')
        metrics = launcher.train(
            name='demo', scene='tabular_classification', train_data=csv_path,
            label_column='label', model_dir=model_dir, metric='accuracy',
            time_budget=5, estimator_list=['lgbm'], seed=42)
        self.assertTrue(os.path.isfile(os.path.join(model_dir, 'automl.pkl')))
        self.assertTrue(os.path.isfile(os.path.join(model_dir, 'metrics.json')))
        self.assertEqual(metrics['best_estimator'], 'lgbm')
        self.assertEqual(metrics['task'], 'classification')
        self.assertIn('best_loss', metrics)
        saved = json.load(open(os.path.join(model_dir, 'metrics.json'), encoding='utf-8'))
        self.assertEqual(saved['label_column'], 'label')

    def test_main_returns_nonzero_on_bad_scene(self):
        tmp = tempfile.mkdtemp(prefix='automl_train_')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        csv_path = _write_csv(os.path.join(tmp, 'train.csv'))
        code = launcher.main(['--name', 'demo', '--scene', 'bad_scene', '--train_data', csv_path,
                              '--label_column', 'label', '--model_dir', os.path.join(tmp, 'model')])
        self.assertEqual(code, 1)


class _FakePredictor:
    """测试用假模型：模拟 FLAML AutoML 的 predict(df) 接口。"""

    def predict(self, dataframe):
        return ['class-' + str(v) for v in dataframe['x1'].tolist()]


class ServerTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='automl_server_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.model_dir = os.path.join(self.tmp, 'model')
        os.makedirs(self.model_dir)
        with open(os.path.join(self.model_dir, 'automl.pkl'), 'wb') as f:
            pickle.dump(_FakePredictor(), f)
        spec = importlib.util.spec_from_file_location('automl_server', os.path.join(JOB_DIR, 'server.py'))
        self.server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.server)

    def test_load_model_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.server.load_model(os.path.join(self.tmp, 'nope'))

    def test_health_and_predict(self):
        from fastapi.testclient import TestClient
        app = self.server.create_app(self.model_dir)
        client = TestClient(app)
        self.assertEqual(client.get('/health').status_code, 200)
        resp = client.post('/predict', json={'rows': [{'x1': 0.1, 'x2': 0.2}, {'x1': 0.9, 'x2': 1.0}]})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['result'][0]['prediction'], ['class-0.1', 'class-0.9'])

    def test_predict_rejects_empty_rows(self):
        from fastapi.testclient import TestClient
        client = TestClient(self.server.create_app(self.model_dir))
        resp = client.post('/predict', json={'rows': []})
        self.assertEqual(resp.status_code, 400)

    def test_predict_rejects_missing_body(self):
        from fastapi.testclient import TestClient
        client = TestClient(self.server.create_app(self.model_dir))
        resp = client.post('/predict', json={'other': 1})
        self.assertEqual(resp.status_code, 400)


if __name__ == '__main__':
    unittest.main()
