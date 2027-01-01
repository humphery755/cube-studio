# -*- coding: utf-8 -*-
"""paddlespeech 训练评估入口：PaddleSpeech FastSpeech2 TTS 微调薄封装。

上游项目：PaddleSpeech（Apache-2.0）。本脚本渲染训练配置（覆盖 epoch/batch/学习率/种子），
准备预训练 checkpoint 目录后调用 `paddlespeech/t2s/exps/fastspeech2/train.py`。
参数契约对齐官方 05-任务模板/00-模板总览.md paddlespeech-train 条目
（--language/--dataset_dir/--pretrained_model_dir/--tools_dir/--output_dir/--epochs/...）。
"""
import argparse
import os
import shutil
import subprocess
import sys

import yaml

DEFAULT_TOOLS_DIR = '/opt/PaddleSpeech'


def build_parser():
    parser = argparse.ArgumentParser('paddlespeech FastSpeech2 TTS 训练与微调')
    parser.add_argument('--language', type=str, choices=['zh', 'en'], default='zh',
                        help='语种：zh 中文 / en 英文')
    parser.add_argument('--dataset_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/paddlespeech/dataset',
                        help='PaddleSpeech 预处理后的数据集目录（含 metadata.jsonl / phone_id_map.txt）')
    parser.add_argument('--pretrained_model_dir', type=str, default='',
                        help='PaddleSpeech 预训练 checkpoint 目录（含 snapshot_iter_*.pdz + records.jsonl）')
    parser.add_argument('--tools_dir', type=str, default=DEFAULT_TOOLS_DIR,
                        help='PaddleSpeech 源码目录（空则尝试从已安装包定位）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/paddlespeech/output',
                        help='训练输出目录（checkpoint 与 run_config.yaml）')
    parser.add_argument('--epochs', type=int, default=200, help='训练轮数（max_epoch）')
    parser.add_argument('--batch_size', type=int, default=64, help='batch size')
    parser.add_argument('--learning_rate', type=float, default=0.001, help='学习率')
    parser.add_argument('--config', type=str, default='',
                        help='自定义 FastSpeech2 yaml 配置；留空用内置 conf/fastspeech2.yaml')
    parser.add_argument('--ngpu', type=int, default=1, help='GPU 数量（0=CPU）')
    parser.add_argument('--num_workers', type=int, default=2, help='DataLoader 并发数')
    parser.add_argument('--seed', type=int, default=10086, help='随机种子')
    parser.add_argument('--resume', type=str, default='',
                        help='续训 checkpoint 文件(.pdz)或目录；复制到 output_dir/checkpoints')
    return parser


def validate_args(args):
    if int(args.epochs) < 1:
        raise ValueError('--epochs 必须 >= 1')
    if int(args.batch_size) < 1:
        raise ValueError('--batch_size 必须 >= 1')
    if float(args.learning_rate) <= 0:
        raise ValueError('--learning_rate 必须 > 0')
    if int(args.ngpu) < 0:
        raise ValueError('--ngpu 不能为负数')
    if int(args.num_workers) < 0:
        raise ValueError('--num_workers 不能为负数')


def resolve_tools_dir(raw):
    """定位 PaddleSpeech 源码目录（需含 paddlespeech/t2s/exps/fastspeech2/train.py）。"""
    candidates = []
    if raw:
        candidates.append(raw)
    else:
        try:
            import paddlespeech
            package_dir = os.path.dirname(os.path.abspath(paddlespeech.__file__))
            candidates.append(os.path.dirname(package_dir))
        except ImportError:
            pass
        env_dir = os.environ.get('PADDLESPEECH_TOOLS_DIR', '')
        if env_dir:
            candidates.append(env_dir)
    for root in candidates:
        script = os.path.join(root, 'paddlespeech', 't2s', 'exps', 'fastspeech2', 'train.py')
        if os.path.isfile(script):
            return os.path.abspath(root)
    raise FileNotFoundError('未找到 PaddleSpeech 源码工具目录（需含 paddlespeech/t2s/exps/fastspeech2/train.py）；'
                            '请设置 --tools_dir，当前尝试: %s' % (candidates or [raw]))


def _first_existing(dataset_dir, relative_paths):
    for rel in relative_paths:
        path = os.path.join(dataset_dir, rel)
        if os.path.isfile(path):
            return os.path.abspath(path)
    return None


def resolve_dataset_files(dataset_dir):
    """解析 PaddleSpeech 预处理数据集产物（兼容 dump/ 前缀与非 dump 前缀布局）。"""
    if not dataset_dir or not os.path.isdir(dataset_dir):
        raise FileNotFoundError('--dataset_dir 不存在: %s' % dataset_dir)
    train_meta = _first_existing(dataset_dir, [
        'dump/train/norm/metadata.jsonl', 'train/norm/metadata.jsonl', 'train/metadata.jsonl',
    ])
    if not train_meta:
        raise FileNotFoundError(
            '未找到训练 metadata.jsonl（尝试 dump/train/norm/metadata.jsonl、'
            'train/norm/metadata.jsonl、train/metadata.jsonl）于 %s' % dataset_dir)
    dev_meta = _first_existing(dataset_dir, [
        'dump/dev/norm/metadata.jsonl', 'dev/norm/metadata.jsonl', 'dev/metadata.jsonl',
    ])
    if not dev_meta:
        raise FileNotFoundError(
            '未找到验证 metadata.jsonl（尝试 dump/dev/norm/metadata.jsonl、'
            'dev/norm/metadata.jsonl、dev/metadata.jsonl）于 %s' % dataset_dir)
    phones = _first_existing(dataset_dir, ['dump/phone_id_map.txt', 'phone_id_map.txt'])
    if not phones:
        raise FileNotFoundError('未找到 phone_id_map.txt（尝试 dump/phone_id_map.txt、phone_id_map.txt）于 %s'
                                % dataset_dir)
    speaker = _first_existing(dataset_dir, ['dump/speaker_id_map.txt', 'speaker_id_map.txt'])
    return {'train_metadata': train_meta, 'dev_metadata': dev_meta,
            'phones_dict': phones, 'speaker_dict': speaker}


def default_config_path():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'conf', 'fastspeech2.yaml')
    if not os.path.isfile(path):
        raise FileNotFoundError('内置 FastSpeech2 配置缺失: %s' % path)
    return path


def render_config(args, base_config_path=None):
    """读取基础 FastSpeech2 yaml 并覆盖训练超参，返回 yaml 文本。"""
    path = base_config_path or args.config or default_config_path()
    if not os.path.isfile(path):
        raise FileNotFoundError('FastSpeech2 配置文件不存在: %s' % path)
    with open(path, encoding='utf-8') as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ValueError('配置不是 yaml 映射: %s' % path)
    for key in ('model', 'optimizer'):
        if key not in cfg or not isinstance(cfg[key], dict):
            raise ValueError('配置缺少 %s 段: %s' % (key, path))
    cfg['max_epoch'] = int(args.epochs)
    cfg['batch_size'] = int(args.batch_size)
    cfg['num_workers'] = int(args.num_workers)
    cfg['seed'] = int(args.seed)
    cfg['optimizer']['learning_rate'] = float(args.learning_rate)
    return yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)


def prepare_checkpoints(args):
    """把 --pretrained_model_dir / --resume 复制到 output_dir/checkpoints 供 PaddleSpeech 续训。"""
    target_dir = os.path.join(os.path.abspath(args.output_dir), 'checkpoints')
    copied = False
    if args.pretrained_model_dir:
        source = args.pretrained_model_dir
        if not os.path.isdir(source):
            raise FileNotFoundError('--pretrained_model_dir 不存在: %s' % source)
        pdz_files = []
        for root, _dirs, files in os.walk(source):
            for name in files:
                if name.endswith('.pdz'):
                    pdz_files.append(os.path.join(root, name))
        if not pdz_files:
            raise FileNotFoundError('--pretrained_model_dir 下未找到 .pdz checkpoint: %s' % source)
        os.makedirs(target_dir, exist_ok=True)
        shutil.copytree(source, target_dir, dirs_exist_ok=True)
        copied = True
    if args.resume:
        source = args.resume
        if not os.path.exists(source):
            raise FileNotFoundError('--resume 不存在: %s' % source)
        os.makedirs(target_dir, exist_ok=True)
        if os.path.isdir(source):
            shutil.copytree(source, target_dir, dirs_exist_ok=True)
        else:
            if not source.endswith('.pdz'):
                raise ValueError('--resume 期望 .pdz 文件或目录，当前: %s' % source)
            shutil.copy(source, os.path.join(target_dir, os.path.basename(source)))
            record = os.path.join(os.path.dirname(source), 'records.jsonl')
            if os.path.isfile(record):
                shutil.copy(record, os.path.join(target_dir, 'records.jsonl'))
        copied = True
    return target_dir if copied else None


def build_train_command(args, files, config_path, tools_dir):
    """构造 PaddleSpeech fastspeech2/train.py 命令。"""
    script = os.path.join(tools_dir, 'paddlespeech', 't2s', 'exps', 'fastspeech2', 'train.py')
    if not os.path.isfile(script):
        raise FileNotFoundError('PaddleSpeech 训练入口不存在: %s' % script)
    cmd = [
        sys.executable, script,
        '--config', config_path,
        '--train-metadata', files['train_metadata'],
        '--dev-metadata', files['dev_metadata'],
        '--output-dir', os.path.abspath(args.output_dir),
        '--ngpu', str(int(args.ngpu)),
        '--phones-dict', files['phones_dict'],
    ]
    if files.get('speaker_dict'):
        cmd.extend(['--speaker-dict', files['speaker_dict']])
    return cmd


def run_training(args, runner=None):
    """校验、渲染配置、准备 checkpoint 并执行 PaddleSpeech 训练；返回命令列表。"""
    validate_args(args)
    tools_dir = resolve_tools_dir(args.tools_dir)
    files = resolve_dataset_files(args.dataset_dir)
    os.makedirs(args.output_dir, exist_ok=True)
    config_text = render_config(args)
    config_path = os.path.join(os.path.abspath(args.output_dir), 'run_config.yaml')
    with open(config_path, 'w', encoding='utf-8') as f:
        f.write(config_text)
    prepare_checkpoints(args)
    cmd = build_train_command(args, files, config_path, tools_dir)
    env = dict(os.environ)
    env['PYTHONPATH'] = tools_dir + os.pathsep + env.get('PYTHONPATH', '')
    run = runner or subprocess.run
    run(cmd, cwd=tools_dir, check=True, env=env)
    return cmd


def main(argv=None, runner=None):
    args = build_parser().parse_args(argv)
    run_training(args, runner=runner)
    print('PaddleSpeech FastSpeech2 训练完成，输出目录: %s' % args.output_dir)
    return 0


if __name__ == '__main__':
    sys.exit(main())
