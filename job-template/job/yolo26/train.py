# -*- coding: utf-8 -*-
"""yolo26 目标检测训练入口（Ultralytics YOLO 薄封装）。

上游项目：Ultralytics（AGPL-3.0），调用 `YOLO(weights).train(...)` 完成训练。
参数契约对齐官方 05-任务模板/07-多媒体CV语音.md yolo26 节：
--train/--val/--classes/--batch_size/--epochs/--weights/--save_model_path/--worker/--img_size。
训练完成后把 best.pt 拷贝到 --save_model_path，并写平台指标 /metric.json（METRIC_PATH 可覆盖）。
"""
import argparse
import json
import os
import re
import shutil
import sys

# COCO 80 类默认值（与官方模板一致）
COCO_CLASSES = [
    'person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat',
    'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog',
    'horse', 'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella',
    'handbag', 'tie', 'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite',
    'baseball bat', 'baseball glove', 'skateboard', 'surfboard', 'tennis racket', 'bottle',
    'wine glass', 'cup', 'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple', 'sandwich',
    'orange', 'broccoli', 'carrot', 'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch',
    'potted plant', 'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse', 'remote',
    'keyboard', 'cell phone', 'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book',
    'clock', 'vase', 'scissors', 'teddy bear', 'hair drier', 'toothbrush',
]


def build_parser():
    parser = argparse.ArgumentParser('yolo26 目标检测训练')
    parser.add_argument('--train', type=str, default='', help='训练数据集配置地址（txt/yaml/目录）')
    parser.add_argument('--val', type=str, default='', help='验证数据集配置地址（txt/yaml/目录）')
    parser.add_argument('--classes', type=str, default=','.join(COCO_CLASSES), help='目标类别，逗号分隔')
    parser.add_argument('--batch_size', type=int, default=16, help='batch size')
    parser.add_argument('--epochs', type=int, default=300, help='训练轮数')
    parser.add_argument('--weights', type=str, default='/yolo26/yolo26n.pt',
                        help='预训练权重文件（/yolo26/yolo26{n,s,m,l,x}.pt 或自有微调模型）')
    parser.add_argument('--save_model_path', type=str, default='', help='最优模型保存路径')
    parser.add_argument('--worker', type=int, default=8, help='数据加载并发数')
    parser.add_argument('--img_size', type=str, default='640', help='训练/测试图像尺寸，单值或 宽,高')
    return parser


def parse_classes(raw):
    """逗号串（兼容中文逗号）→ 类别列表；空值回落 COCO 80 类。"""
    if raw is None:
        return list(COCO_CLASSES)
    text = str(raw).replace('，', ',')
    classes = [item.strip() for item in text.split(',') if item.strip()]
    return classes or list(COCO_CLASSES)


def parse_img_size(raw):
    """图像尺寸：'640' → 640；'640,480' → [640, 480]；其它形态显式报错。"""
    text = str(raw if raw is not None else '').strip()
    parts = [p.strip() for p in re.split(r'[,，]', text) if p.strip()]
    if not parts:
        raise ValueError('--img_size 不能为空')
    try:
        values = [int(p) for p in parts]
    except ValueError:
        raise ValueError('--img_size 期望整数或 宽,高，当前: %r' % raw)
    if any(v <= 0 for v in values):
        raise ValueError('--img_size 必须为正整数，当前: %r' % raw)
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return values
    raise ValueError('--img_size 最多两个值（宽,高），当前: %r' % raw)


def build_data_yaml(classes, train_path, val_path):
    """生成 Ultralytics 数据集 yaml 文本（train/val 路径 + names 映射）。"""
    if not train_path:
        raise ValueError('--train 不能为空')
    lines = ['train: %s' % train_path]
    if val_path:
        lines.append('val: %s' % val_path)
    lines.append('names:')
    for index, name in enumerate(classes):
        lines.append('  %d: %s' % (index, name))
    return '\n'.join(lines) + '\n'


def detect_device(env=None):
    """按平台注入的 GPU 资源判断设备：有卡用 '0'，否则 'cpu'。"""
    source = os.environ if env is None else env
    raw = source.get('KFJ_TASK_RESOURCE_GPU', '') or source.get('RESOURCE_GPU', '')
    raw = str(raw).split('(')[0].split(',')[-1].strip()
    if not raw:
        return 'cpu'
    try:
        gpu = float(raw)
    except ValueError:
        raise ValueError('GPU 资源字段非法: %r' % raw)
    return '0' if gpu > 0 else 'cpu'


def find_last_weight(project_dir):
    """查找续训用的 last.pt（存在返回路径，否则 None）。"""
    for root, _dirs, files in os.walk(project_dir):
        if 'last.pt' in files:
            return os.path.join(root, 'last.pt')
    return None


def find_best_weight(project_dir):
    """查找训练产出的 best.pt；缺失显式报错。"""
    candidates = []
    for root, _dirs, files in os.walk(project_dir):
        if 'best.pt' in files:
            candidates.append(os.path.join(root, 'best.pt'))
    if not candidates:
        raise RuntimeError('训练完成后未找到 best.pt（目录 %s）' % project_dir)
    return sorted(candidates)[0]


def build_metric(project_dir, save_model_path):
    """平台展示用指标（results.png 存在时附带图片路径）。"""
    image_path = ''
    for root, _dirs, files in os.walk(project_dir):
        if 'results.png' in files:
            image_path = os.path.join(root, 'results.png')
            break
    return {
        'metric_type': 'image',
        'describe': '训练评估指标',
        'image': image_path,
        'model_path': save_model_path,
    }


def _default_yolo_loader(weights):
    from ultralytics import YOLO
    return YOLO(weights)


def run_training(args, yolo_loader=None, metric_path=None, env=None):
    """执行训练并落最佳权重与指标；返回指标 dict。"""
    if not args.train:
        raise ValueError('必须提供 --train（训练数据集配置地址）')
    if not args.save_model_path:
        raise ValueError('必须提供 --save_model_path（模型保存地址）')

    save_abs = os.path.abspath(args.save_model_path)
    save_dir = os.path.dirname(save_abs)
    os.makedirs(save_dir, exist_ok=True)
    project_dir = os.path.join(save_dir, 'yolo26_train')
    data_yaml_path = os.path.join(save_dir, 'yolo26_data.yaml')
    classes = parse_classes(args.classes)
    with open(data_yaml_path, 'w', encoding='utf-8') as f:
        f.write(build_data_yaml(classes, args.train, args.val))

    device = detect_device(env)
    loader = yolo_loader or _default_yolo_loader
    img_size = parse_img_size(args.img_size)

    source_env = os.environ if env is None else env
    workflow_node = source_env.get('WORKFLOW_NODE_NAME', '')
    resumed = False
    if workflow_node and not workflow_node.endswith('(0)'):
        last_weight = find_last_weight(project_dir)
        if last_weight:
            model = loader(last_weight)
            model.train(resume=True, data=data_yaml_path, epochs=args.epochs, imgsz=img_size,
                        batch=args.batch_size, device=device, project=project_dir, name='run',
                        workers=args.worker, patience=args.epochs, exist_ok=True)
            resumed = True

    if not resumed:
        # 新训练清空本算子专用训练目录（不触碰用户其它文件）
        shutil.rmtree(project_dir, ignore_errors=True)
        model = loader(args.weights)
        model.train(data=data_yaml_path, epochs=args.epochs, imgsz=img_size,
                    batch=args.batch_size, device=device, project=project_dir, name='run',
                    workers=args.worker, patience=args.epochs, exist_ok=True)

    best_weight = find_best_weight(project_dir)
    if os.path.exists(save_abs):
        os.remove(save_abs)
    shutil.copy(best_weight, save_abs)

    metric = build_metric(project_dir, save_abs)
    target = metric_path or os.environ.get('METRIC_PATH', '/metric.json')
    target_dir = os.path.dirname(target)
    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
    with open(target, 'w', encoding='utf-8') as f:
        json.dump(metric, f, ensure_ascii=False, indent=2)
    return metric


def main(argv=None, yolo_loader=None, metric_path=None):
    args = build_parser().parse_args(argv)
    metric = run_training(args, yolo_loader=yolo_loader, metric_path=metric_path)
    print('训练完成，模型已保存: %s' % metric['model_path'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
