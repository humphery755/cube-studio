"""AIHub 参考应用 app1：合成几何图形图像分类（sklearn 逻辑回归，不依赖外网权重）。

- 数据集：圆形/方形/三角形三类 48x48 RGB 合成图（随机底色、前景色、位置与尺寸，带噪声感），本地生成；
- 训练：`python app.py train --save_model_dir model` 产出 model.pkl + metrics.json；
- 推理：`python app.py inference --image example.jpg` 或 Web/Gradio、同步 API；
- 自动化标注：labelstudio_predict 输出 Label Studio choices 标注结果；
- 流推理：rtsp_inference 在帧上叠加分类结果。
"""
import base64
import io
import json
import os
import pickle

import numpy as np
from PIL import Image, ImageDraw

from cubestudio.aihub.model import Field, Field_type, Model, Validator, check_has_load

CLASSES = ('circle', 'square', 'triangle')
IMAGE_SIZE = 48
APP_DIR = os.path.dirname(os.path.abspath(__file__))


def draw_shape(shape, size=IMAGE_SIZE, rng=None):
    """绘制单个合成图形样本（随机底色/前景色/边距）。"""
    rng = rng or np.random.default_rng()
    background = tuple(int(v) for v in rng.integers(190, 240, 3))
    foreground = tuple(int(v) for v in rng.integers(0, 170, 3))
    img = Image.new('RGB', (size, size), background)
    draw = ImageDraw.Draw(img)
    margin = int(rng.integers(4, 13))
    box = [margin, margin, size - margin, size - margin]
    if shape == 'circle':
        draw.ellipse(box, fill=foreground)
    elif shape == 'square':
        draw.rectangle(box, fill=foreground)
    elif shape == 'triangle':
        draw.polygon([(size // 2, margin), (size - margin, size - margin), (margin, size - margin)],
                     fill=foreground)
    else:
        raise ValueError('未知图形类别: %s' % shape)
    return img


def feature_vector(img):
    """图像特征：16x16 灰度缩略图（256 维）+ 三通道 16-bin 直方图（48 维）。"""
    img = img.convert('RGB')
    gray = np.asarray(img.convert('L').resize((16, 16)), dtype=np.float32).reshape(-1) / 255.0
    arr = np.asarray(img, dtype=np.uint8)
    histograms = []
    for channel in range(3):
        hist, _ = np.histogram(arr[:, :, channel], bins=16, range=(0, 256))
        histograms.append(hist.astype(np.float32) / max(arr[:, :, channel].size, 1))
    return np.concatenate([gray] + histograms)


class App1_Model(Model):
    name = 'app1'
    label = 'app1图形分类示例'
    describe = '合成图形（圆形/方形/三角形）图像分类参考应用：sklearn 逻辑回归，本地合成数据训练，不依赖外网权重'
    field = '机器视觉'
    scenes = '图像分类'
    status = 'online'
    version = 'v20270101'
    images = 'ccr.ccs.tencentyun.com/cube-studio/aihub:app1'
    pic = 'example.jpg'
    doc = 'https://github.com/data-infra/cube-studio/tree/main/aihub/deep-learning/app1'
    train_inputs = [
        Field(Field_type.number, name='--samples_per_class', label='每类样本数', default='40',
              describe='合成训练样本数（每类）', validators=Validator(min_value=5)),
        Field(Field_type.text, name='--epochs', label='训练轮数', default='200',
              describe='逻辑回归最大迭代轮数', validators=Validator(min_value=10)),
    ]
    inference_outputs = ['text']
    inference_inputs = [
        Field(Field_type.image, name='image', label='待分类图片', default='',
              describe='待分类图片（本地路径 / URL / base64 / 示例名）', validators=Validator(required=True)),
    ]
    web_examples = [
        {'label': '示例图片 example.jpg', 'input': {'image': 'example.jpg'}},
    ]
    inference_resource = {'resource_memory': '2G', 'resource_cpu': '2', 'resource_gpu': '0'}

    def __init__(self):
        self.has_load = False
        self.model = None
        self.classes = list(CLASSES)

    def set_dataset(self, save_dataset_dir=None, samples_per_class=60, seed=42):
        """生成合成示例数据集：<dir>/dataset.csv（image,label）+ images/<label>_<i>.png。"""
        save_dataset_dir = save_dataset_dir or os.path.join(os.getcwd(), 'dataset')
        images_dir = os.path.join(save_dataset_dir, 'images')
        os.makedirs(images_dir, exist_ok=True)
        rng = np.random.default_rng(int(seed))
        rows = ['image,label']
        for label in CLASSES:
            for index in range(int(samples_per_class)):
                rel_path = 'images/%s_%d.png' % (label, index)
                draw_shape(label, rng=rng).save(os.path.join(save_dataset_dir, rel_path))
                rows.append('%s,%s' % (rel_path, label))
        with open(os.path.join(save_dataset_dir, 'dataset.csv'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(rows) + '\n')
        return save_dataset_dir

    def _read_dataset(self, dataset_dir):
        csv_path = os.path.join(dataset_dir, 'dataset.csv')
        if not os.path.isfile(csv_path):
            raise FileNotFoundError('数据集不存在: %s' % csv_path)
        features, labels = [], []
        with open(csv_path, encoding='utf-8') as f:
            f.readline()
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rel_path, label = line.split(',', 1)
                with Image.open(os.path.join(dataset_dir, rel_path)) as img:
                    features.append(feature_vector(img))
                labels.append(label)
        if len(set(labels)) < 2:
            raise ValueError('训练数据类别不足（至少 2 类）: %s' % sorted(set(labels)))
        return np.asarray(features), np.asarray(labels)

    def train(self, save_model_dir=None, save_dataset_dir=None, samples_per_class=60, epochs=200,
              seed=42, **kwargs):
        """训练：合成数据集（或读取已有）→ 逻辑回归 → 保存 model.pkl 与 metrics.json。"""
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import accuracy_score
        from sklearn.model_selection import train_test_split

        save_model_dir = save_model_dir or os.path.join(os.getcwd(), 'model')
        dataset_dir = save_dataset_dir or os.path.join(save_model_dir, 'dataset')
        if not os.path.isfile(os.path.join(dataset_dir, 'dataset.csv')):
            self.set_dataset(save_dataset_dir=dataset_dir, samples_per_class=int(samples_per_class), seed=int(seed))
        features, labels = self._read_dataset(dataset_dir)
        x_train, x_val, y_train, y_val = train_test_split(
            features, labels, test_size=0.25, random_state=int(seed), stratify=labels)
        classifier = LogisticRegression(max_iter=int(epochs))
        classifier.fit(x_train, y_train)
        accuracy = float(accuracy_score(y_val, classifier.predict(x_val)))
        os.makedirs(save_model_dir, exist_ok=True)
        with open(os.path.join(save_model_dir, 'model.pkl'), 'wb') as f:
            pickle.dump({'model': classifier, 'classes': [str(c) for c in classifier.classes_],
                         'image_size': IMAGE_SIZE}, f)
        metrics = {
            'accuracy': round(accuracy, 4),
            'samples': int(len(labels)),
            'classes': [str(c) for c in classifier.classes_],
            'algorithm': 'logistic_regression',
            'framework': 'sklearn',
        }
        with open(os.path.join(save_model_dir, 'metrics.json'), 'w', encoding='utf-8') as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)
        return save_model_dir

    @check_has_load
    def load_model(self, save_model_dir=None, **kwargs):
        model_dir = save_model_dir or os.getenv('MODEL_PATH', '') or os.path.join(os.getcwd(), 'model')
        model_file = os.path.join(model_dir, 'model.pkl')
        if not os.path.isfile(model_file):
            raise FileNotFoundError(
                '模型文件不存在: %s（请先执行 python app.py train --save_model_dir <dir> 或传 --save_model_dir）' % model_file)
        with open(model_file, 'rb') as f:
            bundle = pickle.load(f)
        self.model = bundle['model']
        self.classes = bundle.get('classes') or list(CLASSES)

    def _load_image(self, image):
        """把 路径/URL/base64/PIL/ndarray 统一为 PIL.Image（无法读取时显式报错）。"""
        if isinstance(image, Image.Image):
            return image.convert('RGB')
        if isinstance(image, np.ndarray):
            return Image.fromarray(image.astype(np.uint8)).convert('RGB')
        text = str(image or '').strip()
        if not text:
            raise ValueError('缺少待分类图片（image 为空）')
        if text.startswith('data:image'):
            text = text.split(',', 1)[1]
        if text.startswith(('http://', 'https://')):
            import requests
            response = requests.get(text, timeout=(10, 60))
            if response.status_code != 200:
                raise RuntimeError('图片下载失败 HTTP %s: %s' % (response.status_code, text))
            return Image.open(io.BytesIO(response.content)).convert('RGB')
        for candidate in (text, os.path.join(APP_DIR, text)):
            if os.path.isfile(candidate):
                return Image.open(candidate).convert('RGB')
        try:
            raw = base64.b64decode(text, validate=True)
            return Image.open(io.BytesIO(raw)).convert('RGB')
        except Exception as e:
            raise FileNotFoundError('无法读取图片（本地路径/URL/base64 均不可用）: %s（%s）' % (text[:80], e))

    def _predict(self, img):
        if self.model is None:
            raise RuntimeError('模型尚未加载：请先调用 load_model()')
        features = feature_vector(img).reshape(1, -1)
        probabilities = self.model.predict_proba(features)[0]
        index = int(probabilities.argmax())
        return str(self.model.classes_[index]), float(probabilities[index])

    def inference(self, image, **kwargs):
        """推理：返回 [{text: JSON 结果, label, score}]。"""
        label, score = self._predict(self._load_image(image))
        return [{
            'text': json.dumps({'label': label, 'score': round(score, 4)}, ensure_ascii=False),
            'label': label,
            'score': round(score, 4),
        }]

    def labelstudio_predict(self, tasks, project=None, label_config=None, force_reload=False,
                            try_fetch=True, params=None, model_version=None, **kwargs):
        """自动化标注：按 Label Studio ML Backend 协议返回 choices 标注结果。"""
        allowed_labels = []
        if label_config:
            import xml.etree.ElementTree as ET
            try:
                root = ET.fromstring(label_config)
            except ET.ParseError as e:
                raise ValueError('label_config 不是合法 XML: %s' % e)
            allowed_labels = [el.get('value') for el in root.iter('Choice') if el.get('value')]
        version = '%s-%s' % (self.name, self.version)
        results = []
        for task in tasks or []:
            data = task.get('data', {}) if isinstance(task, dict) else {}
            image_value = data.get('image') or data.get('img') or data.get('image_url') or ''
            img = self._load_image(image_value)
            label, score = self._predict(img)
            annotations = []
            if not allowed_labels or label in allowed_labels:
                width, height = img.size
                annotations.append({
                    'original_width': width,
                    'original_height': height,
                    'image_rotation': 0,
                    'value': {'choices': [label]},
                    'from_name': 'label',
                    'to_name': 'image',
                    'type': 'choices',
                    'origin': 'prediction',
                    'score': int(score * 100),
                })
            results.append({
                'result': annotations,
                'score': int(score * 100),
                'model_version': version,
            })
        return {'results': results, 'model_version': version}

    def rtsp_inference(self, img: np.ndarray, **kwargs) -> np.ndarray:
        """流推理：对 BGR 帧分类并在左上角叠加类别与置信度，返回同尺寸帧。"""
        if self.model is None:
            self.load_model()
        if img is None or getattr(img, 'ndim', 0) != 3:
            raise ValueError('rtsp_inference 需要 HxWx3 图像帧')
        rgb = img[:, :, ::-1] if img.shape[2] == 3 else img
        label, score = self._predict(Image.fromarray(np.ascontiguousarray(rgb, dtype=np.uint8)).convert('RGB'))
        pil = Image.fromarray(np.ascontiguousarray(img[:, :, ::-1], dtype=np.uint8))
        ImageDraw.Draw(pil).text((8, 8), '%s %.2f' % (label, score), fill=(255, 0, 0))
        return np.ascontiguousarray(np.asarray(pil)[:, :, ::-1])


model = App1_Model()


if __name__ == '__main__':
    model.run()
