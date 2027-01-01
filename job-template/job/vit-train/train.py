# -*- coding: utf-8 -*-
"""vit 图像分类训练/评估入口（HuggingFace transformers ViT Trainer 薄封装）。

上游项目：HuggingFace transformers（Apache-2.0）`ViTForImageClassification` + `Trainer`，
模型权重可来自 HuggingFace Hub 或 ModelScope 镜像/本地目录。
参数契约对齐官方 05-任务模板/00-模板总览.md vit-train 条目
（--model_dir/--dataset_dir/--output_dir/--train_split/--eval_split/--num_classes/...）。
"""
import argparse
import json
import os
import random
import sys

IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')


def build_parser():
    parser = argparse.ArgumentParser('vit 图像分类训练与评估')
    parser.add_argument('--model_dir', type=str, default='google/vit-base-patch16-224',
                        help='预训练模型目录或 Hub 模型名（如 google/vit-base-patch16-224）')
    parser.add_argument('--dataset_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/vit/dataset',
                        help='图像数据集根目录（ImageFolder 类别子目录，或含 train/val 子目录）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/vit/output',
                        help='模型与指标输出目录')
    parser.add_argument('--train_split', type=float, default=0.8, help='训练集比例')
    parser.add_argument('--eval_split', type=float, default=0.2, help='评估集比例')
    parser.add_argument('--num_classes', type=int, default=0, help='类别数（0=按数据集自动推断）')
    parser.add_argument('--epochs', type=int, default=10, help='训练轮数')
    parser.add_argument('--batch_size', type=int, default=16, help='batch size')
    parser.add_argument('--learning_rate', type=float, default=2e-5, help='学习率')
    parser.add_argument('--img_size', type=int, default=224, help='输入图像尺寸')
    parser.add_argument('--num_workers', type=int, default=4, help='DataLoader 并发数')
    parser.add_argument('--seed', type=int, default=42, help='随机种子')
    parser.add_argument('--mode', type=str, choices=['train', 'eval'], default='train',
                        help='train 训练 / eval 加载 output_dir 模型评估')
    return parser


def _list_class_dir(root):
    """扫描 `<root>/<class>/*` 结构，返回 [(图片绝对路径, 类别名)] 与类别列表（按名排序）。"""
    if not os.path.isdir(root):
        raise FileNotFoundError('数据集目录不存在: %s' % root)
    samples = []
    for class_name in sorted(os.listdir(root)):
        if class_name.startswith('.'):
            continue
        class_dir = os.path.join(root, class_name)
        if not os.path.isdir(class_dir):
            continue
        for walk_root, dirs, files in os.walk(class_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
            for name in sorted(files):
                if name.startswith('.') or not name.lower().endswith(IMAGE_EXTS):
                    continue
                samples.append((os.path.join(walk_root, name), class_name))
    classes = sorted({label for _path, label in samples})
    if not samples:
        raise ValueError('目录 %s 下未找到任何图像（支持 %s）' % (root, ','.join(IMAGE_EXTS)))
    return samples, classes


def validate_split_ratios(train_split, eval_split):
    if not (0 < float(train_split) <= 1.0):
        raise ValueError('--train_split 必须在 (0,1] 内，当前: %s' % train_split)
    if not (0 <= float(eval_split) <= 1.0):
        raise ValueError('--eval_split 必须在 [0,1] 内，当前: %s' % eval_split)
    if float(train_split) + float(eval_split) > 1.0 + 1e-9:
        raise ValueError('--train_split + --eval_split 不能超过 1，当前: %s + %s'
                         % (train_split, eval_split))


def split_samples(samples, classes, train_split, eval_split, seed):
    """按比例确定性划分数据集，返回 (train[(path,label_idx)], eval[(path,label_idx)])。"""
    validate_split_ratios(train_split, eval_split)
    if not samples:
        raise ValueError('数据集为空，无法划分')
    class_to_idx = {name: idx for idx, name in enumerate(classes)}
    indices = list(range(len(samples)))
    random.Random(seed).shuffle(indices)
    n_total = len(indices)
    n_train = int(n_total * float(train_split))
    if n_train < 1:
        raise ValueError('按 train_split=%s 划分后训练集为空（样本数 %d）' % (train_split, n_total))
    n_eval = int(n_total * float(eval_split))
    train = [(samples[i][0], class_to_idx[samples[i][1]]) for i in indices[:n_train]]
    eval_items = [(samples[i][0], class_to_idx[samples[i][1]])
                  for i in indices[n_train:n_train + n_eval]]
    return train, eval_items


def load_dataset_splits(dataset_dir, train_split, eval_split, seed):
    """加载数据集划分：存在 train/ 与 val/(或 eval/) 子目录时按目录划分，否则按比例随机划分。

    返回 (train, eval_items, classes)。
    """
    if not os.path.isdir(dataset_dir):
        raise FileNotFoundError('数据集目录不存在: %s' % dataset_dir)
    train_dir = os.path.join(dataset_dir, 'train')
    eval_dir = None
    for name in ('val', 'eval'):
        candidate = os.path.join(dataset_dir, name)
        if os.path.isdir(candidate):
            eval_dir = candidate
            break
    if os.path.isdir(train_dir) and eval_dir:
        train_raw, train_classes = _list_class_dir(train_dir)
        eval_raw, eval_classes = _list_class_dir(eval_dir)
        classes = sorted(set(train_classes) | set(eval_classes))
        class_to_idx = {name: idx for idx, name in enumerate(classes)}
        train = [(path, class_to_idx[label]) for path, label in train_raw]
        eval_items = [(path, class_to_idx[label]) for path, label in eval_raw]
        return train, eval_items, classes
    samples, classes = _list_class_dir(dataset_dir)
    train, eval_items = split_samples(samples, classes, train_split, eval_split, seed)
    return train, eval_items, classes


def write_metrics(output_dir, metrics):
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, 'metrics.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    return path


def resolve_class_count(requested, dataset_classes):
    """--num_classes=0 时按数据集推断；非 0 时必须与数据集类别数一致（避免标签错位）。"""
    if requested and int(requested) != len(dataset_classes):
        raise ValueError('--num_classes=%s 与数据集类别数 %d（%s）不一致'
                         % (requested, len(dataset_classes), ','.join(dataset_classes)))
    return int(requested) if requested else len(dataset_classes)


def validate_eval_source(output_dir):
    """eval 模式要求 output_dir 含已训练模型配置。"""
    cfg = os.path.join(output_dir, 'config.json')
    if not os.path.isfile(cfg):
        raise FileNotFoundError('eval 模式需要 %s 下已训练模型（缺 config.json）' % output_dir)
    return output_dir


def _lazy_imports():
    import torch
    from PIL import Image
    from transformers import (Trainer, TrainingArguments, ViTForImageClassification,
                              ViTImageProcessor)
    return torch, Image, Trainer, TrainingArguments, ViTForImageClassification, ViTImageProcessor


def _make_dataset_class(torch, Image, processor, samples):
    class ImageListDataset(torch.utils.data.Dataset):
        def __len__(self):
            return len(samples)

        def __getitem__(self, index):
            path, label = samples[index]
            with Image.open(path) as img:
                inputs = processor(images=img.convert('RGB'), return_tensors='pt')
            return {'pixel_values': inputs['pixel_values'].squeeze(0),
                    'labels': torch.tensor(label, dtype=torch.long)}

    return ImageListDataset()


def _compute_metrics_fn():
    def compute_metrics(eval_pred):
        import numpy as np
        logits, labels = eval_pred
        preds = np.argmax(logits, axis=-1)
        return {'accuracy': float((preds == labels).mean())}
    return compute_metrics


def train_model(args):
    """训练 ViT 分类模型并保存到 output_dir；返回指标 dict。"""
    torch, Image, Trainer, TrainingArguments, ViTForImageClassification, ViTImageProcessor = _lazy_imports()
    train_samples, eval_samples, classes = load_dataset_splits(
        args.dataset_dir, args.train_split, args.eval_split, args.seed)
    num_classes = resolve_class_count(args.num_classes, classes)
    processor = ViTImageProcessor.from_pretrained(args.model_dir)
    if hasattr(processor, 'size'):
        processor.size = {'height': args.img_size, 'width': args.img_size}
    model = ViTForImageClassification.from_pretrained(
        args.model_dir, num_labels=num_classes, ignore_mismatched_sizes=True)
    train_ds = _make_dataset_class(torch, Image, processor, train_samples)
    eval_ds = _make_dataset_class(torch, Image, processor, eval_samples) if eval_samples else None
    eval_kwargs = {}
    if eval_ds is not None:
        eval_kwargs = {'eval_strategy': 'epoch', 'load_best_model_at_end': True,
                       'metric_for_best_model': 'accuracy'}
    training_args = TrainingArguments(
        output_dir=args.output_dir,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        save_strategy='epoch',
        logging_steps=10,
        seed=args.seed,
        dataloader_num_workers=args.num_workers,
        report_to='none',
        remove_unused_columns=False,
        **eval_kwargs,
    )
    trainer = Trainer(model=model, args=training_args, train_dataset=train_ds,
                      eval_dataset=eval_ds,
                      compute_metrics=_compute_metrics_fn() if eval_ds is not None else None)
    trainer.train()
    metrics = {'num_classes': num_classes, 'classes': classes,
               'num_train': len(train_samples), 'num_eval': len(eval_samples)}
    if eval_ds is not None:
        eval_result = trainer.evaluate()
        metrics['accuracy'] = float(eval_result.get('eval_accuracy', 0.0))
    trainer.save_model(args.output_dir)
    processor.save_pretrained(args.output_dir)
    metrics['model_dir'] = os.path.abspath(args.output_dir)
    write_metrics(args.output_dir, metrics)
    return metrics


def evaluate_model(args):
    """加载 output_dir 已训练模型在评估集上评估；返回指标 dict。"""
    torch, Image, Trainer, TrainingArguments, ViTForImageClassification, ViTImageProcessor = _lazy_imports()
    validate_eval_source(args.output_dir)
    train_samples, eval_samples, classes = load_dataset_splits(
        args.dataset_dir, args.train_split, args.eval_split, args.seed)
    if not eval_samples:
        raise ValueError('评估集为空（--eval_split 或数据集划分结果为空）')
    num_classes = resolve_class_count(args.num_classes, classes)
    processor = ViTImageProcessor.from_pretrained(
        args.output_dir if os.path.isfile(os.path.join(args.output_dir, 'preprocessor_config.json'))
        else args.model_dir)
    model = ViTForImageClassification.from_pretrained(args.output_dir)
    eval_ds = _make_dataset_class(torch, Image, processor, eval_samples)
    training_args = TrainingArguments(
        output_dir=os.path.join(args.output_dir, 'eval_tmp'),
        per_device_eval_batch_size=args.batch_size,
        dataloader_num_workers=args.num_workers,
        report_to='none',
        remove_unused_columns=False,
    )
    trainer = Trainer(model=model, args=training_args, eval_dataset=eval_ds,
                      compute_metrics=_compute_metrics_fn())
    eval_result = trainer.evaluate()
    metrics = {'accuracy': float(eval_result.get('eval_accuracy', 0.0)),
               'num_classes': num_classes, 'classes': classes,
               'num_train': len(train_samples), 'num_eval': len(eval_samples),
               'model_dir': os.path.abspath(args.output_dir)}
    write_metrics(args.output_dir, metrics)
    return metrics


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.mode == 'eval':
        metrics = evaluate_model(args)
    else:
        metrics = train_model(args)
    print('ViT %s 完成: %s' % (args.mode, json.dumps(metrics, ensure_ascii=False)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
