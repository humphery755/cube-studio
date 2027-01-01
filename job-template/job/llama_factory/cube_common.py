# -*- coding: utf-8 -*-
"""LLaMA-Factory 算子公共逻辑：参数 -> 上游 JSON 配置映射与进程调用。

上游项目 hiyouga/LLaMA-Factory（Apache-2.0），入口为 `llamafactory-cli`（src/train.py、
src/export_model.py 等）。本模块只做平台表单参数到上游配置键的适配，不实现训练算法。
"""
import argparse
import json
import os
import subprocess
import sys

STAGE_TRAIN = 'sft'
STAGE_PPO = 'ppo'
STAGE_RM = 'rm'

# LLaMA-Factory 默认值（与官方文档 05-任务模板/05-大模型.md 参数表对齐）
DEFAULT_MODEL_NAME = 'deepseek-ai/DeepSeek-R1-Distill-Qwen-7B'
DEFAULT_TEMPLATE = 'deepseek3'
DEFAULT_DATASET = 'identity'
DEFAULT_RM_DATASET = 'dpo_zh_demo'


def str2bool(value):
    """平台表单的布尔值以字符串传入（true/false）。"""
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in ('true', '1', 'yes', 'y', 'on'):
        return True
    if lowered in ('false', '0', 'no', 'n', 'off'):
        return False
    raise argparse.ArgumentTypeError('无法解析布尔值: %r' % value)


def build_train_config(args):
    """把入口参数映射为 LLaMA-Factory train/ppo/rm 配置字典。"""
    config = {
        'stage': args.stage,
        'do_train': args.do_train,
        'model_name_or_path': args.model_path or args.model_name,
        'dataset': args.dataset,
        'template': args.template,
        'finetuning_type': args.finetuning_type,
        'lora_target': args.lora_target,
        'output_dir': args.output_dir,
        'per_device_train_batch_size': args.per_device_train_batch_size,
        'gradient_accumulation_steps': args.gradient_accumulation_steps,
        'lr_scheduler_type': args.lr_scheduler_type,
        'logging_steps': args.logging_steps,
        'save_steps': args.save_steps,
        'learning_rate': args.learning_rate,
        'num_train_epochs': args.num_train_epochs,
        'max_grad_norm': args.max_grad_norm,
        'fp16': args.fp16,
    }
    if args.max_samples > 0:
        config['max_samples'] = args.max_samples
    if args.quantization_bit != 'none':
        config['quantization_bit'] = int(args.quantization_bit)

    if args.stage == STAGE_PPO:
        rm_lora = getattr(args, 'model_rm_lora_path', '') or ''
        # LLaMA-Factory PPO 要求 reward_model；有 lora 路径时按 lora 奖励模型加载
        config['reward_model'] = args.model_path or args.model_name
        if rm_lora:
            config['reward_model_adapters'] = rm_lora
            config['reward_model_type'] = 'lora'
        else:
            config['reward_model_type'] = 'full'
    return config


def build_export_config(args):
    """LoRA 合并导出配置（上游 export_model.py / llamafactory-cli export）。"""
    if args.finetuning_type != 'lora':
        raise ValueError('--merge_lora 仅支持 finetuning_type=lora，当前为 %s' % args.finetuning_type)
    return {
        'model_name_or_path': args.model_path or args.model_name,
        'adapter_name_or_path': args.output_dir,
        'template': args.template,
        'finetuning_type': 'lora',
        'export_dir': args.output_dir.rstrip('/') + '_merged',
        'export_size': 4,
    }


def build_eval_config(args):
    """评估配置（上游 llamafactory-cli eval / EvaluationArguments）。"""
    config = {
        'model_name_or_path': args.model_path,
        'task': args.task,
        'template': args.template,
        'lang': args.lang,
        'n_shot': args.n_shot,
        'batch_size': args.batch_size,
        'save_dir': args.output_dir,
        'finetuning_type': args.finetuning_type,
    }
    if args.adapter_model_path:
        config['adapter_name_or_path'] = args.adapter_model_path
    return config


def write_config(config, path):
    """写 JSON 配置文件（LLaMA-Factory 的 read_args 显式支持 .json 配置）。"""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    return path


def run_llamafactory(subcommand, config_path, workdir=None):
    """调用上游 llamafactory-cli（train/eval/export），失败直接上抛非零退出。"""
    workdir = workdir or os.path.dirname(os.path.abspath(__file__))
    cmd = [sys.executable, '-m', 'llamafactory.cli', subcommand, config_path]
    print('run llamafactory: %s (cwd=%s)' % (' '.join(cmd), workdir), flush=True)
    subprocess.run(cmd, cwd=workdir, check=True)
    return 0


def run_train_stage(args, workdir=None):
    """执行训练（SFT/PPO/RM）并按需合并 LoRA。"""
    workdir = workdir or os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(args.output_dir, 'cube_%s_config.json' % args.stage)
    write_config(build_train_config(args), config_path)
    run_llamafactory('train', config_path, workdir=workdir)
    if args.merge_lora:
        export_path = os.path.join(args.output_dir, 'cube_export_config.json')
        write_config(build_export_config(args), export_path)
        run_llamafactory('export', export_path, workdir=workdir)
    return 0
