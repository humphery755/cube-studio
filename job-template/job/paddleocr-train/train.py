# -*- coding: utf-8 -*-
"""paddleocr 训练与评估入口：PaddleOCR PP-OCRv5 文本识别(rec)/检测(det) 训练、评估薄封装。

上游项目：PaddleOCR（Apache-2.0）。本脚本不重写训练算法：生成 PaddleOCR `-o` 配置覆盖项，
调用其 `tools/train.py` / `tools/eval.py` 完成训练与评估。
参数契约对齐官方 05-任务模板/00-模板总览.md paddleocr-train 条目
（--task/--dataset_dir/--pretrained_model/--output_dir/--train_label_file/...）。
"""
import argparse
import os
import subprocess
import sys


def build_parser():
    parser = argparse.ArgumentParser('paddleocr PP-OCRv5 训练与评估')
    parser.add_argument('--task', type=str, choices=['rec', 'det'], default='rec',
                        help='任务类型：rec 文本识别 / det 文本检测')
    parser.add_argument('--dataset_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/paddleocr/dataset',
                        help='数据集根目录（标签文件与图片相对该目录）')
    parser.add_argument('--pretrained_model', type=str, default='',
                        help='预训练模型前缀或目录（eval 模式必填）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/paddleocr/output',
                        help='模型与日志输出目录')
    parser.add_argument('--train_label_file', type=str, default='train.txt',
                        help='训练标签文件（相对 dataset_dir 或绝对路径）')
    parser.add_argument('--val_label_file', type=str, default='val.txt',
                        help='验证标签文件（相对 dataset_dir 或绝对路径）')
    parser.add_argument('--model_size', type=str, choices=['mobile', 'server'], default='mobile',
                        help='PP-OCRv5 规格：mobile / server')
    parser.add_argument('--config', type=str, default='',
                        help='自定义基础 yaml 配置；留空按 task/model_size 选官方 PP-OCRv5 配置')
    parser.add_argument('--epochs', type=int, default=100, help='训练轮数')
    parser.add_argument('--batch_size', type=int, default=8, help='单卡 batch size')
    parser.add_argument('--learning_rate', type=float, default=0.001, help='学习率')
    parser.add_argument('--img_height', type=int, default=48, help='训练图像高度（rec 常用 48，det 常配合 640）')
    parser.add_argument('--img_width', type=int, default=320, help='训练图像宽度')
    parser.add_argument('--num_workers', type=int, default=4, help='DataLoader 并发数')
    parser.add_argument('--resume', type=str, default='', help='续训 checkpoint 目录/前缀')
    parser.add_argument('--mode', type=str, choices=['train', 'eval'], default='train',
                        help='train 训练 / eval 仅评估')
    parser.add_argument('--paddleocr_dir', type=str, default='/opt/PaddleOCR',
                        help='PaddleOCR 源码目录（含 tools/train.py 与 configs/）')
    return parser


def resolve_label_file(dataset_dir, raw, name):
    """解析标签文件为绝对路径；不存在显式报错。"""
    if not raw:
        raise ValueError('%s 不能为空' % name)
    path = raw if os.path.isabs(raw) else os.path.join(dataset_dir, raw)
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError('%s 不存在: %s' % (name, path))
    return path


def validate_dataset(args):
    """校验数据集目录与 train/val 标签文件，返回解析后的路径字典。"""
    if not args.dataset_dir or not os.path.isdir(args.dataset_dir):
        raise FileNotFoundError('--dataset_dir 不存在: %s' % args.dataset_dir)
    train_label = resolve_label_file(args.dataset_dir, args.train_label_file, '--train_label_file')
    val_label = resolve_label_file(args.dataset_dir, args.val_label_file, '--val_label_file')
    return {
        'train_label': train_label,
        'val_label': val_label,
        'train_dir': os.path.dirname(train_label),
        'val_dir': os.path.dirname(val_label),
    }


def resolve_base_config(args):
    """确定 PaddleOCR 基础 yaml 配置路径并校验存在。"""
    if args.config:
        if not os.path.isfile(args.config):
            raise FileNotFoundError('--config 不存在: %s' % args.config)
        return os.path.abspath(args.config)
    path = os.path.join(args.paddleocr_dir, 'configs', args.task, 'PP-OCRv5',
                        'PP-OCRv5_%s_%s.yml' % (args.model_size, args.task))
    if not os.path.isfile(path):
        raise FileNotFoundError(
            'PaddleOCR 官方配置不存在: %s（请确认 --paddleocr_dir 指向 PaddleOCR 源码目录）' % path)
    return os.path.abspath(path)


def build_override_options(args, paths):
    """构造 PaddleOCR `-o` 配置覆盖列表（Key=Value 字符串）。"""
    options = [
        'Global.epoch_num=%d' % args.epochs,
        'Global.save_model_dir=%s' % os.path.abspath(args.output_dir),
        'Global.d2s_train_image_shape=[3,%d,%d]' % (args.img_height, args.img_width),
        'Optimizer.lr.learning_rate=%s' % args.learning_rate,
        'Train.dataset.data_dir=%s' % paths['train_dir'],
        'Train.dataset.label_file_list=[%s]' % paths['train_label'],
        'Train.loader.batch_size_per_card=%d' % args.batch_size,
        'Train.loader.num_workers=%d' % args.num_workers,
        'Eval.dataset.data_dir=%s' % paths['val_dir'],
        'Eval.dataset.label_file_list=[%s]' % paths['val_label'],
        'Eval.loader.batch_size_per_card=%d' % args.batch_size,
        'Eval.loader.num_workers=%d' % args.num_workers,
    ]
    if args.pretrained_model:
        options.append('Global.pretrained_model=%s' % args.pretrained_model)
    elif args.mode == 'eval':
        raise ValueError('--mode eval 必须提供 --pretrained_model（待评估模型前缀/目录）')
    if args.resume:
        options.append('Global.checkpoints=%s' % args.resume)
    return options


def build_command(args, base_config, options, paths):
    """返回 (cmd, cwd)：train 走 tools/train.py，eval 走 tools/eval.py。"""
    if args.mode == 'eval':
        script = os.path.join(args.paddleocr_dir, 'tools', 'eval.py')
    else:
        script = os.path.join(args.paddleocr_dir, 'tools', 'train.py')
    if not os.path.isfile(script):
        raise FileNotFoundError('PaddleOCR 入口脚本不存在: %s' % script)
    cmd = [sys.executable, script, '-c', base_config, '-o'] + options
    return cmd, args.paddleocr_dir


def run_paddleocr(args, runner=None):
    """校验输入并执行 PaddleOCR 训练/评估；返回执行命令列表。"""
    paths = validate_dataset(args)
    base_config = resolve_base_config(args)
    options = build_override_options(args, paths)
    cmd, cwd = build_command(args, base_config, options, paths)
    os.makedirs(args.output_dir, exist_ok=True)
    run = runner or subprocess.run
    run(cmd, cwd=cwd, check=True)
    return cmd


def main(argv=None, runner=None):
    args = build_parser().parse_args(argv)
    run_paddleocr(args, runner=runner)
    print('PaddleOCR %s 模式完成，输出目录: %s' % (args.mode, args.output_dir))
    return 0


if __name__ == '__main__':
    sys.exit(main())
