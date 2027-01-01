# -*- coding: utf-8 -*-
"""yolo26 算子单测：参数契约、训练/评估纯函数与桩模型流程、服务纯函数、RTSP 地址解析。

不导入 ultralytics/gradio/cv2（桩模型注入）。
运行：cd job-template && PYTHONPATH=job/yolo26 ../.venv/bin/python -m unittest discover -s job/yolo26/tests
"""
import ast
import csv
import importlib.util
import json
import os
import shutil
import tempfile
import types
import unittest
from types import SimpleNamespace

import train
import app as yolo_app
import server
import rtsp
from labelstudio import LabelStudio_ML_Backend


def _load_script(filename):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), filename)
    spec = importlib.util.spec_from_file_location(filename.replace('-', '_').replace('.py', ''), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


eval_yolo = _load_script('eval-yolo.py')


def _ast_arg_names(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) \
                    and first.value.startswith('--'):
                names.add(first.value)
    return names


class StubBoxes:
    def __init__(self, cls_list, conf_list, xywhn_list, xyxy_list):
        self.cls = cls_list
        self.conf = conf_list
        self.xywhn = xywhn_list
        self.xyxy = xyxy_list


def _fake_result():
    return SimpleNamespace(
        names={0: 'person', 1: 'bicycle'},
        boxes=StubBoxes([0, 1], [0.9, 0.5],
                        [[0.5, 0.5, 0.2, 0.4], [0.25, 0.25, 0.1, 0.1]],
                        [[10, 20, 30, 40], [5, 5, 15, 15]]),
        orig_shape=(100, 200),
    )


class ArgparseContractTest(unittest.TestCase):
    def test_train_argparse_matches_documented_set(self):
        expected = {'--train', '--val', '--classes', '--batch_size', '--epochs',
                    '--weights', '--save_model_path', '--worker', '--img_size'}
        self.assertEqual(_ast_arg_names(train.__file__), expected)

    def test_train_defaults(self):
        args = train.build_parser().parse_args([])
        self.assertEqual(args.batch_size, 16)
        self.assertEqual(args.epochs, 300)
        self.assertEqual(args.weights, '/yolo26/yolo26n.pt')
        self.assertEqual(args.worker, 8)
        self.assertEqual(args.img_size, '640')
        self.assertEqual(len(train.parse_classes(args.classes)), 80)

    def test_eval_argparse_names(self):
        expected = {'--model', '--root', '--images_dir', '--labels_dir',
                    '--imgsz', '--conf_thres', '--iou_thres', '--output'}
        self.assertEqual(_ast_arg_names(eval_yolo.__file__), expected)

    def test_server_argparse_names(self):
        names = _ast_arg_names(server.__file__)
        self.assertTrue({'--rtsp', '--model', '--host', '--port'} <= names)


class TrainHelpersTest(unittest.TestCase):
    def test_parse_classes_comma_and_chinese_comma(self):
        self.assertEqual(train.parse_classes('cat, dog，bird'), ['cat', 'dog', 'bird'])
        self.assertEqual(train.parse_classes('  '), train.COCO_CLASSES)

    def test_parse_img_size(self):
        self.assertEqual(train.parse_img_size('640'), 640)
        self.assertEqual(train.parse_img_size('640,480'), [640, 480])
        for bad in ('', 'abc', '-1', '1,2,3'):
            with self.assertRaises(ValueError, msg=bad):
                train.parse_img_size(bad)

    def test_build_data_yaml(self):
        text = train.build_data_yaml(['cat', 'dog'], '/data/train', '/data/val')
        self.assertIn('train: /data/train', text)
        self.assertIn('val: /data/val', text)
        self.assertIn('0: cat', text)
        self.assertIn('1: dog', text)
        with self.assertRaises(ValueError):
            train.build_data_yaml(['cat'], '', '')

    def test_detect_device(self):
        self.assertEqual(train.detect_device({}), 'cpu')
        self.assertEqual(train.detect_device({'KFJ_TASK_RESOURCE_GPU': '1(1,0.5)'}), '0')
        self.assertEqual(train.detect_device({'RESOURCE_GPU': '0'}), 'cpu')
        with self.assertRaises(ValueError):
            train.detect_device({'KFJ_TASK_RESOURCE_GPU': 'gpu(1,abc)'})

    def test_run_training_with_stub_yolo(self):
        tmp = tempfile.mkdtemp(prefix='yolo26_train_')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        calls = []

        class StubModel:
            def __init__(self, weights):
                self.weights = weights
                calls.append(('load', weights))

            def train(self, **kwargs):
                calls.append(('train', kwargs))
                run_dir = os.path.join(kwargs['project'], kwargs['name'])
                os.makedirs(os.path.join(run_dir, 'weights'), exist_ok=True)
                with open(os.path.join(run_dir, 'weights', 'best.pt'), 'wb') as f:
                    f.write(b'best-weight')
                with open(os.path.join(run_dir, 'weights', 'last.pt'), 'wb') as f:
                    f.write(b'last-weight')
                with open(os.path.join(run_dir, 'results.png'), 'wb') as f:
                    f.write(b'png')

        save_path = os.path.join(tmp, 'out', 'model_best.pt')
        metric_path = os.path.join(tmp, 'metric.json')
        argv = ['--train', '/data/train.txt', '--val', '/data/val.txt', '--classes', 'cat,dog',
                '--batch_size', '2', '--epochs', '5', '--img_size', '320,256',
                '--save_model_path', save_path]
        rc = train.main(argv, yolo_loader=StubModel, metric_path=metric_path)
        self.assertEqual(rc, 0)
        self.assertEqual(calls[0], ('load', '/yolo26/yolo26n.pt'))
        kwargs = calls[1][1]
        self.assertEqual(kwargs['epochs'], 5)
        self.assertEqual(kwargs['batch'], 2)
        self.assertEqual(kwargs['imgsz'], [320, 256])
        self.assertEqual(kwargs['device'], 'cpu')
        with open(save_path, 'rb') as f:
            self.assertEqual(f.read(), b'best-weight')
        metric = json.load(open(metric_path, encoding='utf-8'))
        self.assertEqual(metric['model_path'], save_path)
        self.assertTrue(metric['image'].endswith('results.png'))
        data_yaml = os.path.join(tmp, 'out', 'yolo26_data.yaml')
        self.assertIn('0: cat', open(data_yaml, encoding='utf-8').read())

    def test_run_training_missing_best_raises(self):
        tmp = tempfile.mkdtemp(prefix='yolo26_nobest_')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)

        class NoBest:
            def __init__(self, weights):
                pass

            def train(self, **kwargs):
                os.makedirs(os.path.join(kwargs['project'], kwargs['name']), exist_ok=True)

        with self.assertRaises(RuntimeError):
            train.main(['--train', '/x/train.txt', '--save_model_path',
                        os.path.join(tmp, 'best.pt')],
                       yolo_loader=NoBest, metric_path=os.path.join(tmp, 'm.json'))

    def test_run_training_requires_train_and_save_path(self):
        args = train.build_parser().parse_args(['--save_model_path', '/tmp/a.pt'])
        with self.assertRaises(ValueError):
            train.run_training(args, yolo_loader=lambda w: None)
        args = train.build_parser().parse_args(['--train', '/x.txt'])
        with self.assertRaises(ValueError):
            train.run_training(args, yolo_loader=lambda w: None)


class EvalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='yolo26_eval_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_load_yolo_labels_pixel_and_normalized(self):
        path = os.path.join(self.tmp, 'a.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('0 0.5 0.5 0.2 0.4\n# comment\n\n1 0.25 0.25 0.1 0.1\n')
        boxes = eval_yolo.load_yolo_labels(path, 200, 100)
        self.assertEqual(len(boxes), 2)
        self.assertEqual(boxes[0]['cls'], 0)
        self.assertAlmostEqual(boxes[0]['xyxy'][0], 80.0)
        self.assertAlmostEqual(boxes[0]['xyxy'][3], 70.0)
        norm = eval_yolo.load_yolo_labels(path)
        self.assertAlmostEqual(norm[0]['xyxy'][0], 0.4)
        bad = os.path.join(self.tmp, 'bad.txt')
        with open(bad, 'w', encoding='utf-8') as f:
            f.write('0 0.5 0.5\n')
        with self.assertRaises(ValueError):
            eval_yolo.load_yolo_labels(bad)

    def test_box_iou(self):
        self.assertAlmostEqual(eval_yolo.box_iou([0, 0, 10, 10], [0, 0, 10, 10]), 1.0)
        self.assertAlmostEqual(eval_yolo.box_iou([0, 0, 10, 10], [20, 20, 30, 30]), 0.0)
        self.assertAlmostEqual(eval_yolo.box_iou([0, 0, 10, 10], [5, 0, 15, 10]), 50.0 / 150.0)

    def test_compute_ap_perfect_and_empty(self):
        self.assertAlmostEqual(eval_yolo.compute_ap([0.5, 1.0], [1.0, 1.0]), 1.0)
        self.assertEqual(eval_yolo.compute_ap([], []), 0.0)
        # 一 TP 一 FP，召回序列 [1.0] 精度 [0.5] → AP=0.5
        self.assertAlmostEqual(eval_yolo.compute_ap([1.0], [0.5]), 0.5)

    def test_discover_dataset_modes_and_errors(self):
        root = os.path.join(self.tmp, 'ds')
        os.makedirs(os.path.join(root, 'images'))
        os.makedirs(os.path.join(root, 'labels'))
        open(os.path.join(root, 'images', 'a.jpg'), 'w').close()
        open(os.path.join(root, 'labels', 'a.txt'), 'w').close()
        pairs = eval_yolo.discover_dataset(root=root)
        self.assertEqual(len(pairs), 1)
        self.assertTrue(pairs[0][1].endswith('a.txt'))
        pairs2 = eval_yolo.discover_dataset(
            images_dir=os.path.join(root, 'images'), labels_dir=os.path.join(root, 'labels'))
        self.assertEqual(len(pairs2), 1)
        with self.assertRaises(ValueError):
            eval_yolo.discover_dataset(root=root, images_dir=os.path.join(root, 'images'))
        with self.assertRaises(ValueError):
            eval_yolo.discover_dataset()
        with self.assertRaises(FileNotFoundError):
            eval_yolo.discover_dataset(root=os.path.join(self.tmp, 'missing'))

    def test_evaluate_pairs_perfect_and_false_positive(self):
        lbl = os.path.join(self.tmp, 'a.txt')
        with open(lbl, 'w', encoding='utf-8') as f:
            f.write('0 0.5 0.5 0.4 0.4\n')
        size_fn = lambda p: (100, 100)

        def perfect(img):
            return [{'cls': 0, 'conf': 0.9, 'xyxy': [30, 30, 70, 70]}]

        res = eval_yolo.evaluate_pairs([('a.jpg', lbl)], perfect, conf_thres=0.25,
                                       iou_thres=0.5, size_fn=size_fn)
        self.assertAlmostEqual(res['mAP@IoU'], 1.0)
        self.assertAlmostEqual(res['precision'], 1.0)
        self.assertAlmostEqual(res['recall'], 1.0)
        self.assertEqual(res['per_class']['0']['num_gt'], 1)

        def with_fp(img):
            return [{'cls': 0, 'conf': 0.9, 'xyxy': [30, 30, 70, 70]},
                    {'cls': 1, 'conf': 0.8, 'xyxy': [0, 0, 10, 10]}]

        res_fp = eval_yolo.evaluate_pairs([('a.jpg', lbl)], with_fp, conf_thres=0.25,
                                          iou_thres=0.5, size_fn=size_fn)
        self.assertAlmostEqual(res_fp['precision'], 0.5)
        self.assertAlmostEqual(res_fp['recall'], 1.0)
        self.assertAlmostEqual(res_fp['per_class']['1']['ap'], 0.0)

    def test_write_outputs_and_metric(self):
        lbl = os.path.join(self.tmp, 'a.txt')
        with open(lbl, 'w', encoding='utf-8') as f:
            f.write('0 0.5 0.5 0.4 0.4\n')
        res = eval_yolo.evaluate_pairs(
            [('a.jpg', lbl)],
            lambda p: [{'cls': 0, 'conf': 0.9, 'xyxy': [30, 30, 70, 70]}],
            size_fn=lambda p: (100, 100))
        out_dir = os.path.join(self.tmp, 'out')
        chart = eval_yolo.write_outputs(res, out_dir)
        self.assertTrue(os.path.exists(os.path.join(out_dir, 'evaluation_results.json')))
        self.assertTrue(os.path.exists(os.path.join(out_dir, 'evaluation_results.csv')))
        self.assertTrue(os.path.exists(chart))
        with open(os.path.join(out_dir, 'evaluation_results.csv'), encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]['class'], '0')
        metric_file = os.path.join(self.tmp, 'metric.json')
        metric = eval_yolo.write_metric(res, chart, metric_file)
        self.assertEqual(metric['mAP@IoU'], 1.0)
        self.assertEqual(json.load(open(metric_file, encoding='utf-8'))['precision'], 1.0)


class ServerHelpersTest(unittest.TestCase):
    def test_format_boxes(self):
        out = server.format_boxes(_fake_result())
        self.assertEqual(out['labels'], ['person', 'bicycle'])
        self.assertEqual(out['scores'], [0.9, 0.5])
        self.assertEqual(out['xywhs'], [[0.5, 0.5, 0.2, 0.4], [0.25, 0.25, 0.1, 0.1]])
        self.assertEqual(out['orig_shape'], [200, 100])
        empty = server.format_boxes(None)
        self.assertEqual(empty, {'labels': [], 'scores': [], 'xywhs': [], 'orig_shape': [0, 0]})

    def test_format_demo_results(self):
        out = server.format_demo_results(_fake_result())
        self.assertEqual(len(out['results']), 2)
        self.assertEqual(out['results'][0]['label'], 'person')
        self.assertEqual(out['results'][0]['box'], [10.0, 20.0, 30.0, 40.0])
        self.assertEqual(server.format_demo_results(None), {'results': []})

    def test_labelstudio_label_config_and_conversion(self):
        cfg = '<View><Image name="image"/><RectangleLabels name="label"><Label value="Person"/><Label value="bicycle"/></RectangleLabels></View>'
        self.assertEqual(server.parse_label_config_labels(cfg), ['Person', 'bicycle'])
        pred = server.format_boxes(_fake_result())
        converted = server.boxes_to_labelstudio(pred, cfg)
        # 第一类 'person' 大小写不敏感匹配 Person；第二类匹配 bicycle
        self.assertEqual(len(converted), 2)
        self.assertEqual(converted[0]['value']['rectanglelabels'], ['Person'])
        self.assertEqual(converted[0]['value']['width'], 20)
        self.assertEqual(converted[0]['value']['height'], 40)
        self.assertEqual(converted[0]['original_width'], 200)
        self.assertEqual(converted[1]['value']['rectanglelabels'], ['bicycle'])

    def test_labelstudio_multi_value_label_matches_any(self):
        cfg = '<View><RectangleLabels name="label"><Label value="cat"/><Label value="dog"/></RectangleLabels></View>'
        pred = {'labels': ['bird, dog'], 'scores': [0.8], 'xywhs': [[0.5, 0.5, 0.2, 0.2]],
                'orig_shape': [100, 100]}
        converted = server.boxes_to_labelstudio(pred, cfg)
        self.assertEqual(converted[0]['value']['rectanglelabels'], ['dog'])

    def test_decode_image_requires_image_field(self):
        with self.assertRaises(ValueError):
            server.decode_image_base64('')

    def test_load_api_markdown_replaces_placeholders(self):
        tmp = tempfile.mkdtemp(prefix='yolo26_api_')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = os.path.join(tmp, 'api.md')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('MODEL_NAME / MODEL_VERSION')
        self.assertEqual(yolo_app.load_api_markdown(path, 'yolo26', 'v1'), 'yolo26 / v1')
        self.assertEqual(yolo_app.load_api_markdown(os.path.join(tmp, 'none.md'), 'm', 'v'), '')

    def test_labelstudio_backend_setup_validation(self):
        backend = LabelStudio_ML_Backend()
        with self.assertRaises(ValueError):
            backend.setup(access_token='x')
        self.assertEqual(backend.setup(access_token='x', hostname='h', project=1), {})
        self.assertEqual(backend.health(), {})
        with self.assertRaises(FileNotFoundError):
            backend.download_image('/no/such/image.jpg')


class RtspTest(unittest.TestCase):
    def test_parse_rtsp_urls_demo_dedupe(self):
        urls = rtsp.parse_rtsp_urls('DEMO,rtsp://a/1,rtsp://a/1,demo')
        self.assertEqual(urls, rtsp.DEMO_URLS + ['rtsp://a/1'])
        self.assertEqual(rtsp.parse_rtsp_urls(''), [])
        self.assertEqual(rtsp.parse_rtsp_urls(None), [])

    def test_parse_rtsp_urls_invalid_raises(self):
        with self.assertRaises(ValueError):
            rtsp.parse_rtsp_urls('not-a-url')
        with self.assertRaises(ValueError):
            rtsp.parse_rtsp_urls('rtsp://a, badtoken')

    def test_resolve_rtsp_setting_cli_priority(self):
        env = {'RTSP_URLS': 'rtsp://env/1'}
        self.assertEqual(rtsp.resolve_rtsp_setting('rtsp://cli/1', env), ['rtsp://cli/1'])
        self.assertEqual(rtsp.resolve_rtsp_setting('', env), ['rtsp://env/1'])
        self.assertEqual(rtsp.resolve_rtsp_setting('', {}), [])


if __name__ == '__main__':
    unittest.main()
