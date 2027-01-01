# -*- coding: utf-8 -*-
"""structbert 文本分类训练/评估入口：ModelScope `nlp-base-trainer` 薄封装。

上游项目：ModelScope（Apache-2.0）`build_trainer(name=Trainers.nlp_base_trainer)` +
StructBERT backbone（`damo/nlp_structbert_backbone_base_std`）。
参数契约对齐官方 05-任务模板/00-模板总览.md structbert-train 条目
（--model_dir/--train_file/--eval_file/--output_dir/--text_column/--label_column/...）。
"""
import argparse
import csv
import json
import os
import sys


def build_parser():
    parser = argparse.ArgumentParser('structbert 文本分类训练与评估')
    parser.add_argument('--model_dir', type=str, default='damo/nlp_structbert_backbone_base_std',
                        help='ModelScope 模型目录或 model id')
    parser.add_argument('--train_file', type=str,
                        default='/mnt/{{creator}}/pipeline/example/structbert/train.csv',
                        help='训练数据文件（csv/tsv/jsonl/json）')
    parser.add_argument('--eval_file', type=str,
                        default='/mnt/{{creator}}/pipeline/example/structbert/eval.csv',
                        help='评估数据文件（csv/tsv/jsonl/json）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/structbert/output',
                        help='训练输出目录（ModelScope work_dir）')
    parser.add_argument('--text_column', type=str, default='text', help='文本列名')
    parser.add_argument('--label_column', type=str, default='label', help='标签列名')
    parser.add_argument('--num_labels', type=int, default=0, help='类别数（0=按数据自动推断）')
    parser.add_argument('--max_length', type=int, default=128, help='最大序列长度')
    parser.add_argument('--epochs', type=int, default=3, help='训练轮数')
    parser.add_argument('--batch_size', type=int, default=16, help='单卡 batch size')
    parser.add_argument('--learning_rate', type=float, default=2e-5, help='学习率')
    parser.add_argument('--seed', type=int, default=42, help='随机种子')
    parser.add_argument('--mode', type=str, choices=['train', 'eval'], default='train',
                        help='train 训练 / eval 加载 output_dir 已训练模型评估')
    parser.add_argument('--delimiter', type=str, default=',',
                        help='csv 分隔符（可用 , / tab / 实际制表符）')
    return parser


def normalize_delimiter(raw):
    """分隔符规范化：',' / 'tab' / '\\t' → 实际字符。"""
    if raw is None or raw == '':
        return ','
    if raw in ('tab', '\\t'):
        return '\t'
    return raw


def load_table(path, delimiter=','):
    """读取 csv/tsv/jsonl/json 为 list[dict]；缺失/空表显式报错。"""
    if not path or not os.path.isfile(path):
        raise FileNotFoundError('数据文件不存在: %s' % path)
    lower = path.lower()
    rows = []
    if lower.endswith(('.jsonl', '.ndjson')):
        with open(path, encoding='utf-8') as f:
            for line_no, line in enumerate(f, 1):
                text = line.strip()
                if not text:
                    continue
                try:
                    item = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError('%s 第 %d 行 JSON 解析失败: %s' % (path, line_no, exc))
                if not isinstance(item, dict):
                    raise ValueError('%s 第 %d 行期望 JSON 对象' % (path, line_no))
                rows.append(item)
    elif lower.endswith('.json'):
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ValueError('%s 期望 JSON 对象数组' % path)
        rows = data
    else:
        with open(path, encoding='utf-8', newline='') as f:
            reader = csv.DictReader(f, delimiter=normalize_delimiter(delimiter))
            fieldnames = reader.fieldnames
            if not fieldnames:
                raise ValueError('数据文件为空或缺少表头: %s' % path)
            rows = list(reader)
    if not rows:
        raise ValueError('数据文件无有效样本: %s' % path)
    return rows


def extract_texts_labels(rows, text_column, label_column):
    """从行字典提取文本与标签；缺列/空值显式报错。标签统一转字符串。"""
    if not rows:
        raise ValueError('数据为空')
    keys = set(rows[0].keys())
    for col, name in ((text_column, 'text_column'), (label_column, 'label_column')):
        if col not in keys:
            raise ValueError('%s=%r 不在数据列中（现有列: %s）' % (name, col, sorted(keys)))
    texts, labels = [], []
    for idx, row in enumerate(rows):
        text = row.get(text_column)
        label = row.get(label_column)
        if text is None or str(text).strip() == '':
            raise ValueError('第 %d 行文本为空（列 %s）' % (idx + 1, text_column))
        if label is None or str(label).strip() == '':
            raise ValueError('第 %d 行标签为空（列 %s）' % (idx + 1, label_column))
        texts.append(str(text))
        labels.append(str(label).strip())
    return texts, labels


def build_label_list(train_labels, eval_labels=None):
    """由训练/评估标签构造稳定有序标签集；类别不足或评估集出现未见类别显式报错。"""
    label_list = sorted(set(train_labels))
    if len(label_list) < 2:
        raise ValueError('文本分类至少需要 2 个类别，当前训练集仅: %s' % label_list)
    if eval_labels is not None:
        unseen = sorted(set(eval_labels) - set(label_list))
        if unseen:
            raise ValueError('评估集包含训练集未出现的标签: %s' % ','.join(unseen))
    return label_list


def validate_num_labels(requested, label_list):
    if requested and int(requested) != len(label_list):
        raise ValueError('--num_labels=%s 与标签数 %d（%s）不一致'
                         % (requested, len(label_list), ','.join(label_list)))
    return len(label_list)


class LocalTableDataset:
    """ModelScope Trainer 可接受的本地数据集（仅实现 __len__/__getitem__）。"""

    def __init__(self, rows, text_column, label_column):
        self.rows = rows
        self.text_column = text_column
        self.label_column = label_column

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        return {self.text_column: str(row[self.text_column]).strip(),
                self.label_column: str(row[self.label_column]).strip()}


def prepare_data(args):
    """加载训练/评估表并校验标签集；返回训练/评估数据集与标签列表。"""
    train_rows = load_table(args.train_file, args.delimiter)
    eval_rows = load_table(args.eval_file, args.delimiter)
    _train_texts, train_labels = extract_texts_labels(train_rows, args.text_column, args.label_column)
    _eval_texts, eval_labels = extract_texts_labels(eval_rows, args.text_column, args.label_column)
    label_list = build_label_list(train_labels, eval_labels)
    validate_num_labels(args.num_labels, label_list)
    train_ds = LocalTableDataset(train_rows, args.text_column, args.label_column)
    eval_ds = LocalTableDataset(eval_rows, args.text_column, args.label_column)
    return {'train_dataset': train_ds, 'eval_dataset': eval_ds, 'labels': label_list,
            'train_size': len(train_rows), 'eval_size': len(eval_rows)}


def training_hyperparams(args, train_size):
    """训练超参（总迭代步数按 batch 与 epoch 估算）。"""
    if args.epochs < 1:
        raise ValueError('--epochs 必须 >= 1')
    if args.batch_size < 1:
        raise ValueError('--batch_size 必须 >= 1')
    total_iters = max(1, int(train_size / args.batch_size) * int(args.epochs))
    return {'max_epochs': int(args.epochs), 'learning_rate': float(args.learning_rate),
            'batch_size': int(args.batch_size), 'total_iters': total_iters,
            'max_length': int(args.max_length), 'seed': int(args.seed)}


def resolve_eval_model_dir(output_dir):
    """定位训练导出的推理模型目录：<output_dir>/output（或 output_dir 本身）。"""
    candidate = os.path.join(output_dir, 'output')
    if os.path.isfile(os.path.join(candidate, 'configuration.json')):
        return candidate
    if os.path.isfile(os.path.join(output_dir, 'configuration.json')):
        return output_dir
    raise FileNotFoundError('未在 %s（或 %s）下找到已训练模型 configuration.json'
                            % (candidate, output_dir))


def load_saved_labels(output_dir):
    """读取训练时写入的 metrics.json 标签列表（eval 需要与训练一致的 label2id）。"""
    path = os.path.join(output_dir, 'metrics.json')
    if not os.path.isfile(path):
        raise FileNotFoundError('缺少 %s（训练产出），无法确定标签映射' % path)
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    labels = data.get('labels')
    if not isinstance(labels, list) or not labels:
        raise ValueError('%s 缺少 labels 列表' % path)
    return labels


def write_metrics(output_dir, metrics):
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, 'metrics.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    return path


def _build_training_args(args, label_list, train_size):
    from modelscope.metainfo import Preprocessors
    from modelscope.trainers.training_args import TrainingArgs
    from modelscope.utils.constant import Tasks
    hp = training_hyperparams(args, train_size)
    return TrainingArgs(
        task=Tasks.text_classification,
        preprocessor_type=Preprocessors.sen_cls_tokenizer,
        train_first_sequence=args.text_column,
        train_label=args.label_column,
        labels=list(label_list),
        max_epochs=hp['max_epochs'],
        optimizer_args={'lr': hp['learning_rate']},
        lr_scheduler_args={'total_iters': hp['total_iters']},
        checkpoint_saving_type='BestCkptSaverHook',
        metric_key='accuracy',
        train_batch_size_per_gpu=hp['batch_size'],
        checkpoint_interval=1,
        train_workers_per_gpu=0,
        checkpoint_by_epoch=False,
        evaluation_interval=1,
        evaluation_by_epoch=False,
        eval_workers_per_gpu=0,
        metrics=['seq-cls-metric'],
    )


def train_structbert(args):
    """调用 ModelScope nlp_base_trainer 微调 StructBERT 分类模型。"""
    from modelscope.metainfo import Trainers
    from modelscope.trainers import build_trainer
    data = prepare_data(args)
    os.makedirs(args.output_dir, exist_ok=True)
    cfg_modify_fn = _build_training_args(args, data['labels'], data['train_size'])
    kwargs = {
        'model': args.model_dir,
        'train_dataset': data['train_dataset'],
        'eval_dataset': data['eval_dataset'],
        'work_dir': args.output_dir,
        'seed': int(args.seed),
        'cfg_modify_fn': cfg_modify_fn,
    }
    os.environ['LOCAL_RANK'] = '0'
    trainer = build_trainer(name=Trainers.nlp_base_trainer, default_args=kwargs)
    trainer.train()
    eval_metrics = trainer.evaluate()
    metrics = {
        'labels': data['labels'],
        'num_labels': len(data['labels']),
        'train_size': data['train_size'],
        'eval_size': data['eval_size'],
        'hyperparams': training_hyperparams(args, data['train_size']),
        'eval': eval_metrics if isinstance(eval_metrics, dict) else {},
        'model_dir': resolve_eval_model_dir(args.output_dir),
    }
    write_metrics(args.output_dir, metrics)
    return metrics


def evaluate_structbert(args):
    """加载 output_dir 已训练模型在评估集上评估。"""
    from modelscope.metainfo import Trainers
    from modelscope.trainers import build_trainer
    model_dir = resolve_eval_model_dir(args.output_dir)
    labels = load_saved_labels(args.output_dir)
    eval_rows = load_table(args.eval_file, args.delimiter)
    _texts, eval_labels = extract_texts_labels(eval_rows, args.text_column, args.label_column)
    unseen = sorted(set(eval_labels) - set(labels))
    if unseen:
        raise ValueError('评估集包含训练标签之外的类别: %s' % ','.join(unseen))
    eval_ds = LocalTableDataset(eval_rows, args.text_column, args.label_column)
    cfg_modify_fn = _build_training_args(args, labels, len(eval_rows))
    kwargs = {
        'model': model_dir,
        'eval_dataset': eval_ds,
        'work_dir': args.output_dir,
        'seed': int(args.seed),
        'cfg_modify_fn': cfg_modify_fn,
    }
    os.environ['LOCAL_RANK'] = '0'
    trainer = build_trainer(name=Trainers.nlp_base_trainer, default_args=kwargs)
    eval_metrics = trainer.evaluate()
    metrics = {
        'labels': labels,
        'eval_size': len(eval_rows),
        'eval': eval_metrics if isinstance(eval_metrics, dict) else {},
        'model_dir': model_dir,
    }
    os.makedirs(args.output_dir, exist_ok=True)
    eval_path = os.path.join(args.output_dir, 'eval_metrics.json')
    with open(eval_path, 'w', encoding='utf-8') as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    return metrics


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.mode == 'eval':
        metrics = evaluate_structbert(args)
    else:
        metrics = train_structbert(args)
    print('StructBERT %s 完成: %s' % (args.mode, json.dumps(metrics, ensure_ascii=False)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
