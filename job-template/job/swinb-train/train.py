# -*- coding: utf-8 -*-
"""swinb 实例分割训练/评估入口：MMDetection CascadeMaskRCNN-SwinB 薄封装。

上游项目：MMDetection（Apache-2.0）3.x，渲染 configs/cascade_mask_rcnn_swinb_template.py
后调用其 `tools/train.py` / `tools/test.py`。
参数契约对齐官方 05-任务模板/00-模板总览.md swinb-train 条目
（--model_dir/--output_dir/--train_ann_file/--eval_ann_file/--train_img_prefix/...）。
"""
import argparse
import os
import subprocess
import sys

OFFICIAL_SWINB_URL = (
    'https://github.com/SwinTransformer/storage/releases/download/v1.0.0/'
    'swin_base_patch4_window7_224.pth'
)


def build_parser():
    parser = argparse.ArgumentParser('swinb CascadeMaskRCNN-SwinB 训练与评估')
    parser.add_argument('--model_dir', type=str, default='',
                        help='Swin-B 预训练权重目录（空则用官方 ImageNet 权重 URL）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/swinb/output',
                        help='训练输出目录（工作目录与检查点）')
    parser.add_argument('--train_ann_file', type=str,
                        default='/mnt/{{creator}}/pipeline/example/swinb/annotations/train.json',
                        help='训练集 COCO 标注 JSON')
    parser.add_argument('--eval_ann_file', type=str,
                        default='/mnt/{{creator}}/pipeline/example/swinb/annotations/val.json',
                        help='验证集 COCO 标注 JSON')
    parser.add_argument('--train_img_prefix', type=str,
                        default='/mnt/{{creator}}/pipeline/example/swinb/images/train',
                        help='训练图片目录')
    parser.add_argument('--eval_img_prefix', type=str,
                        default='/mnt/{{creator}}/pipeline/example/swinb/images/val',
                        help='验证图片目录')
    parser.add_argument('--num_classes', type=int, default=80, help='类别数')
    parser.add_argument('--epochs', type=int, default=12, help='训练轮数')
    parser.add_argument('--batch_size', type=int, default=2, help='单卡 batch size')
    parser.add_argument('--learning_rate', type=float, default=0.0001, help='学习率')
    parser.add_argument('--workers', type=int, default=2, help='DataLoader 并发数')
    parser.add_argument('--img_scale', type=str, default='1333,800', help='Resize 尺寸 宽,高')
    parser.add_argument('--mode', type=str, choices=['train', 'eval'], default='train',
                        help='train 训练 / eval 仅评估')
    parser.add_argument('--tools_dir', type=str, default='/opt/mmdetection',
                        help='MMDetection 源码目录（含 tools/train.py、tools/test.py）')
    parser.add_argument('--config', type=str, default='',
                        help='自定义配置模板路径（与内置模板占位符一致）；留空用内置模板')
    parser.add_argument('--checkpoint', type=str, default='',
                        help='eval 模式权重路径；留空自动取 output_dir 下最新 .pth')
    return parser


def parse_img_scale(raw):
    """'1333,800' → (1333, 800) 正整数元组。"""
    parts = [p.strip() for p in str(raw or '').replace('，', ',').split(',') if p.strip()]
    if len(parts) != 2:
        raise ValueError('--img_scale 期望 宽,高 两个整数，当前: %r' % raw)
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError('--img_scale 必须为整数，当前: %r' % raw)
    if width <= 0 or height <= 0:
        raise ValueError('--img_scale 必须为正整数，当前: %r' % raw)
    return width, height


def resolve_pretrained_checkpoint(model_dir):
    """--model_dir 空 → 官方 Swin-B ImageNet 权重 URL；否则从目录挑 .pth 权重。"""
    if not model_dir:
        return OFFICIAL_SWINB_URL
    if not os.path.isdir(model_dir):
        raise FileNotFoundError('--model_dir 不存在: %s' % model_dir)
    candidates = []
    for root, _dirs, files in os.walk(model_dir):
        for name in files:
            if name.endswith(('.pth', '.pt')):
                candidates.append(os.path.join(root, name))
    if not candidates:
        raise FileNotFoundError('--model_dir 下未找到 .pth/.pt 预训练权重: %s' % model_dir)
    candidates.sort()
    preferred = [p for p in candidates
                 if 'swin' in os.path.basename(p).lower() and 'base' in os.path.basename(p).lower()]
    return preferred[0] if preferred else candidates[0]


def compute_milestones(max_epochs):
    """多步学习率衰减节点（与 12 epoch → [8, 11] 的 Swin 调度一致）。"""
    max_epochs = int(max_epochs)
    if max_epochs < 1:
        raise ValueError('--epochs 必须 >= 1，当前: %s' % max_epochs)
    if max_epochs <= 2:
        return [max_epochs]
    first = max(1, (max_epochs * 2) // 3)
    second = max(first + 1, (max_epochs * 11) // 12)
    if second >= max_epochs:
        second = max_epochs - 1
    if second <= first:
        return [first]
    return [first, second]


def template_path(custom=None):
    if custom:
        if not os.path.isfile(custom):
            raise FileNotFoundError('--config 模板不存在: %s' % custom)
        return os.path.abspath(custom)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'configs', 'cascade_mask_rcnn_swinb_template.py')
    if not os.path.isfile(path):
        raise FileNotFoundError('内置配置模板缺失: %s' % path)
    return path


def _escape(text):
    return str(text).replace('\\', '\\\\').replace("'", "\\'")


def render_config(args, pretrained=None, custom_template=None, load_from=''):
    """渲染配置模板并返回 Python 配置文本；存在未替换占位符显式报错。"""
    pretrained = resolve_pretrained_checkpoint(args.model_dir) if pretrained is None else pretrained
    if custom_template is None:
        custom_template = args.config or None
    width, height = parse_img_scale(args.img_scale)
    with open(template_path(custom_template), encoding='utf-8') as f:
        template = f.read()
    # 类别名仅在评估/展示使用，默认用占位类名；用户可在自定义模板中覆盖
    classes = tuple('class_%d' % i for i in range(int(args.num_classes)))
    replacements = {
        '{{PRETRAINED}}': _escape(pretrained),
        '{{NUM_CLASSES}}': str(int(args.num_classes)),
        '{{IMG_SCALE}}': '(%d, %d)' % (width, height),
        '{{BATCH_SIZE}}': str(int(args.batch_size)),
        '{{WORKERS}}': str(int(args.workers)),
        '{{PERSISTENT}}': 'True' if int(args.workers) > 0 else 'False',
        '{{CLASSES}}': repr(classes),
        '{{TRAIN_ANN}}': _escape(os.path.abspath(args.train_ann_file)),
        '{{TRAIN_IMG}}': _escape(os.path.abspath(args.train_img_prefix)),
        '{{EVAL_ANN}}': _escape(os.path.abspath(args.eval_ann_file)),
        '{{EVAL_IMG}}': _escape(os.path.abspath(args.eval_img_prefix)),
        '{{MAX_EPOCHS}}': str(int(args.epochs)),
        '{{MILESTONES}}': ', '.join(str(m) for m in compute_milestones(args.epochs)),
        '{{LR}}': repr(float(args.learning_rate)),
        '{{LOAD_FROM_EXPR}}': 'None' if not load_from else repr(load_from),
        '{{WORK_DIR}}': _escape(os.path.abspath(args.output_dir)),
    }
    rendered = template
    for key, value in replacements.items():
        rendered = rendered.replace(key, value)
    if '{{' in rendered or '}}' in rendered:
        raise ValueError('配置模板存在未替换占位符: %s' % template_path(custom_template))
    return rendered


def validate_inputs(args, mode):
    """训练/评估输入校验（标注文件与图片目录存在性）。"""
    if not os.path.isdir(args.tools_dir):
        raise FileNotFoundError('--tools_dir 不存在: %s' % args.tools_dir)
    if int(args.num_classes) < 1:
        raise ValueError('--num_classes 必须 >= 1')
    if mode == 'train':
        for label, path in (('--train_ann_file', args.train_ann_file),
                            ('--eval_ann_file', args.eval_ann_file)):
            if not os.path.isfile(path):
                raise FileNotFoundError('%s 不存在: %s' % (label, path))
        for label, path in (('--train_img_prefix', args.train_img_prefix),
                            ('--eval_img_prefix', args.eval_img_prefix)):
            if not os.path.isdir(path):
                raise FileNotFoundError('%s 不存在: %s' % (label, path))
    elif not os.path.isfile(args.eval_ann_file):
        raise FileNotFoundError('--eval_ann_file 不存在: %s' % args.eval_ann_file)
    if mode == 'eval' and not os.path.isdir(args.eval_img_prefix):
        raise FileNotFoundError('--eval_img_prefix 不存在: %s' % args.eval_img_prefix)


def find_latest_checkpoint(output_dir):
    """在 output_dir 下查找最新 .pth 检查点；缺失显式报错。"""
    candidates = []
    if os.path.isdir(output_dir):
        for root, _dirs, files in os.walk(output_dir):
            for name in files:
                if name.endswith('.pth'):
                    candidates.append(os.path.join(root, name))
    if not candidates:
        raise FileNotFoundError('目录 %s 下未找到 .pth 检查点' % output_dir)
    return max(candidates, key=lambda p: (os.path.getmtime(p), p))


def build_command(args, config_path, checkpoint=None, mode=None):
    """train → tools/train.py；eval → tools/test.py <checkpoint>。"""
    mode = mode or args.mode
    if mode == 'eval':
        script = os.path.join(args.tools_dir, 'tools', 'test.py')
        if not checkpoint:
            raise ValueError('eval 模式必须提供 checkpoint')
    else:
        script = os.path.join(args.tools_dir, 'tools', 'train.py')
    if not os.path.isfile(script):
        raise FileNotFoundError('MMDetection 入口脚本不存在: %s' % script)
    if mode == 'eval':
        cmd = [sys.executable, script, config_path, checkpoint,
               '--work-dir', os.path.join(os.path.abspath(args.output_dir), 'eval')]
    else:
        cmd = [sys.executable, script, config_path,
               '--work-dir', os.path.abspath(args.output_dir)]
    return cmd


def run_swinb(args, runner=None, mode=None):
    """渲染配置并执行 MMDetection 训练/评估；返回 (runtime_config_path, cmd)。"""
    mode = mode or args.mode
    validate_inputs(args, mode)
    output_dir = os.path.abspath(args.output_dir)
    os.makedirs(output_dir, exist_ok=True)
    checkpoint = ''
    if mode == 'eval':
        checkpoint = args.checkpoint or find_latest_checkpoint(output_dir)
        if not os.path.isfile(checkpoint):
            raise FileNotFoundError('checkpoint 不存在: %s' % checkpoint)
    rendered = render_config(args, custom_template=args.config or None,
                             load_from=checkpoint if mode == 'eval' else '')
    runtime_cfg = os.path.join(output_dir, '_runtime_swinb_config.py')
    with open(runtime_cfg, 'w', encoding='utf-8') as f:
        f.write(rendered)
    cmd = build_command(args, runtime_cfg, checkpoint=checkpoint, mode=mode)
    run = runner or subprocess.run
    run(cmd, check=True)
    return runtime_cfg, cmd


def main(argv=None, runner=None):
    args = build_parser().parse_args(argv)
    runtime_cfg, _cmd = run_swinb(args, runner=runner)
    print('swinb %s 完成，配置: %s' % (args.mode, runtime_cfg))
    return 0


if __name__ == '__main__':
    sys.exit(main())
