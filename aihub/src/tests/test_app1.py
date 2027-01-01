"""参考应用 app1：合成数据生成 / sklearn 训练 / 推理 / 自动化标注 / 流推理 / info.json。"""
import importlib.util
import json
import os
import shutil
import tempfile
import sys
import unittest

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(SRC))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

APP_FILE = os.path.join(REPO_ROOT, 'aihub', 'deep-learning', 'app1', 'app.py')
EXAMPLE_IMAGE = os.path.join(REPO_ROOT, 'aihub', 'deep-learning', 'app1', 'example.jpg')


def load_app_module():
    spec = importlib.util.spec_from_file_location('aihub_app1', APP_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class App1Test(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mod = load_app_module()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='aihub_app1_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_app_metadata_and_info(self):
        info = self.mod.model.info()
        self.assertEqual(info['name'], 'app1')
        self.assertEqual(info['field'], '机器视觉')
        self.assertEqual(info['inference']['inputs'][0]['name'], 'image')
        self.assertTrue(os.path.isfile(EXAMPLE_IMAGE))

    def test_set_dataset_generates_images_and_csv(self):
        dataset_dir = os.path.join(self.tmp, 'dataset')
        self.mod.model.set_dataset(save_dataset_dir=dataset_dir, samples_per_class=3, seed=1)
        csv_path = os.path.join(dataset_dir, 'dataset.csv')
        lines = open(csv_path, encoding='utf-8').read().strip().splitlines()
        self.assertEqual(lines[0], 'image,label')
        self.assertEqual(len(lines), 1 + 3 * 3)
        for line in lines[1:]:
            rel, label = line.split(',')
            self.assertIn(label, self.mod.CLASSES)
            self.assertTrue(os.path.isfile(os.path.join(dataset_dir, rel)))

    def test_train_inference_round_trip(self):
        model_dir = os.path.join(self.tmp, 'model')
        dataset_dir = os.path.join(self.tmp, 'dataset')
        self.mod.model.train(save_model_dir=model_dir, save_dataset_dir=dataset_dir,
                             samples_per_class=15, epochs=100, seed=7)
        self.assertTrue(os.path.isfile(os.path.join(model_dir, 'model.pkl')))
        metrics = json.load(open(os.path.join(model_dir, 'metrics.json'), encoding='utf-8'))
        self.assertGreaterEqual(metrics['accuracy'], 0.8)
        self.assertEqual(metrics['framework'], 'sklearn')

        instance = self.mod.App1_Model()
        instance.load_model(save_model_dir=model_dir)
        self.assertTrue(instance.has_load)
        result = instance.inference(image=EXAMPLE_IMAGE)
        self.assertEqual(len(result), 1)
        payload = json.loads(result[0]['text'])
        self.assertIn(payload['label'], self.mod.CLASSES)
        self.assertGreater(payload['score'], 0)
        # 再次 load_model 不重复加载（check_has_load）
        instance.model = 'sentinel'
        instance.load_model(save_model_dir=model_dir)
        self.assertEqual(instance.model, 'sentinel')

    def test_inference_accepts_ndarray_and_rejects_empty(self):
        model_dir = os.path.join(self.tmp, 'model')
        dataset_dir = os.path.join(self.tmp, 'dataset')
        self.mod.model.train(save_model_dir=model_dir, save_dataset_dir=dataset_dir,
                             samples_per_class=8, epochs=80, seed=3)
        instance = self.mod.App1_Model()
        instance.load_model(save_model_dir=model_dir)
        import numpy as np
        rng = np.random.default_rng(123)
        frame = self.mod.draw_shape('circle', rng=rng).convert('RGB')
        array = np.asarray(frame)
        result = instance.inference(image=array)
        label = json.loads(result[0]['text'])['label']
        self.assertIn(label, self.mod.CLASSES)
        with self.assertRaises(ValueError):
            instance.inference(image='')

    def test_load_model_missing_file_raises(self):
        instance = self.mod.App1_Model()
        with self.assertRaises(FileNotFoundError):
            instance.load_model(save_model_dir=os.path.join(self.tmp, 'nope'))

    def test_labelstudio_predict(self):
        model_dir = os.path.join(self.tmp, 'model')
        dataset_dir = os.path.join(self.tmp, 'dataset')
        self.mod.model.train(save_model_dir=model_dir, save_dataset_dir=dataset_dir,
                             samples_per_class=10, epochs=80, seed=5)
        instance = self.mod.App1_Model()
        instance.load_model(save_model_dir=model_dir)
        label_config = ('<View><Image name="image" value="$image"/>'
                        '<Choices name="label" toName="image">'
                        '<Choice value="circle"/><Choice value="square"/>'
                        '<Choice value="triangle"/></Choices></View>')
        out = instance.labelstudio_predict(
            tasks=[{'data': {'image': EXAMPLE_IMAGE}}], project=1, label_config=label_config)
        self.assertEqual(out['model_version'], 'app1-v20270101')
        self.assertEqual(len(out['results']), 1)
        annotation = out['results'][0]['result'][0]
        self.assertEqual(annotation['type'], 'choices')
        self.assertIn(annotation['value']['choices'][0], self.mod.CLASSES)
        self.assertEqual(annotation['from_name'], 'label')

    def test_labelstudio_predict_skips_label_not_in_config(self):
        model_dir = os.path.join(self.tmp, 'model')
        dataset_dir = os.path.join(self.tmp, 'dataset')
        self.mod.model.train(save_model_dir=model_dir, save_dataset_dir=dataset_dir,
                             samples_per_class=8, epochs=60, seed=9)
        instance = self.mod.App1_Model()
        instance.load_model(save_model_dir=model_dir)
        label_config = '<View><Choices name="label"><Choice value="only-other"/></Choices></View>'
        out = instance.labelstudio_predict(tasks=[{'data': {'image': EXAMPLE_IMAGE}}],
                                           label_config=label_config)
        self.assertEqual(out['results'][0]['result'], [])

    def test_rtsp_inference_returns_same_shape(self):
        model_dir = os.path.join(self.tmp, 'model')
        dataset_dir = os.path.join(self.tmp, 'dataset')
        self.mod.model.train(save_model_dir=model_dir, save_dataset_dir=dataset_dir,
                             samples_per_class=8, epochs=60, seed=11)
        instance = self.mod.App1_Model()
        instance.load_model(save_model_dir=model_dir)
        import numpy as np
        rng = np.random.default_rng(321)
        frame = np.asarray(self.mod.draw_shape('square', rng=rng).convert('RGB'))[:, :, ::-1].copy()  # BGR
        annotated = instance.rtsp_inference(frame)
        self.assertEqual(annotated.shape, frame.shape)
        self.assertEqual(annotated.dtype, frame.dtype)


if __name__ == '__main__':
    unittest.main()
