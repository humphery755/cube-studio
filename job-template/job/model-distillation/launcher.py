# -*- coding: utf-8 -*-
"""模型蒸馏算子入口（launcher.py）。

上游项目：huggingface/trl（Apache-2.0）+ transformers + peft（Apache-2.0）。
- --method kd：TRL GKDTrainer（教师/学生分布蒸馏）
- --method sft：TRL SFTTrainer（使用已制备的蒸馏数据集微调学生模型）
"""
import argparse
import inspect
import json
import os
import sys

METHODS = ['kd', 'sft']


def str2bool(value):
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in ('true', '1', 'yes', 'y', 'on'):
        return True
    if lowered in ('false', '0', 'no', 'n', 'off'):
        return False
    raise argparse.ArgumentTypeError('无法解析布尔值: %r' % value)


def build_parser():
    parser = argparse.ArgumentParser(description='模型蒸馏（TRL）')
    parser.add_argument('--teacher_model', type=str, default='', help='教师模型路径（kd 模式必填）')
    parser.add_argument('--student_model', type=str, default='', help='学生模型路径（必填）')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='输出目录')
    parser.add_argument('--method', type=str, default='kd', choices=METHODS, help='kd=分布蒸馏 / sft=数据集微调')
    parser.add_argument('--dataset', type=str, default='', help='训练数据集（jsonl 或 txt）')
    parser.add_argument('--max_length', type=int, default=1024, help='最大序列长度')
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--learning_rate', type=float, default=5e-5)
    parser.add_argument('--batch_size', type=int, default=1)
    parser.add_argument('--gradient_accumulation_steps', type=int, default=4)
    parser.add_argument('--temperature', type=float, default=2.0, help='蒸馏温度')
    parser.add_argument('--alpha', type=float, default=0.5, help='KD 与 CE 混合权重')
    parser.add_argument('--lora_rank', type=int, default=8)
    parser.add_argument('--lora_alpha', type=int, default=16)
    parser.add_argument('--merge_lora', type=str2bool, default=False)
    return parser


def build_lora_config(args):
    return {
        'r': args.lora_rank,
        'lora_alpha': args.lora_alpha,
        'lora_dropout': 0.05,
        'target_modules': 'all-linear',
        'task_type': 'CAUSAL_LM',
    }


def build_sft_config(args):
    return {
        'output_dir': args.output_dir,
        'num_train_epochs': args.epochs,
        'learning_rate': args.learning_rate,
        'per_device_train_batch_size': args.batch_size,
        'gradient_accumulation_steps': args.gradient_accumulation_steps,
        'logging_steps': 10,
        'max_length': args.max_length,
        'report_to': 'none',
    }


def build_gkd_config(args):
    return {
        'output_dir': args.output_dir,
        'num_train_epochs': args.epochs,
        'learning_rate': args.learning_rate,
        'per_device_train_batch_size': args.batch_size,
        'gradient_accumulation_steps': args.gradient_accumulation_steps,
        'logging_steps': 10,
        'max_length': args.max_length,
        'report_to': 'none',
        'lmbda': args.alpha,
        'temperature': args.temperature,
    }


def load_distill_dataset(path):
    """读取蒸馏数据集：jsonl 支持 prompt/response 或 text；txt 每行一条 text。"""
    if not path:
        raise ValueError('--dataset 不能为空')
    if not os.path.isfile(path):
        raise FileNotFoundError('数据集不存在: %s' % path)
    rows = []
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if path.endswith('.jsonl') or line.startswith('{'):
                row = json.loads(line)
                if isinstance(row, dict) and row.get('text') and not row.get('prompt'):
                    rows.append({'text': row['text']})
                    continue
                prompt = row.get('prompt') or row.get('instruction') or row.get('question')
                response = row.get('response') or row.get('output') or row.get('answer')
                if not prompt or not response:
                    raise ValueError('数据集行缺少 prompt/response 字段: %s' % line[:120])
                rows.append({'prompt': prompt, 'response': response})
            else:
                rows.append({'text': line})
    if not rows:
        raise ValueError('数据集为空: %s' % path)
    return rows


def render_dataset(rows, tokenizer):
    """把样本行渲染为训练文本（有对话模板时用 apply_chat_template）。"""
    rendered = []
    for row in rows:
        if 'text' in row:
            rendered.append({'text': row['text']})
            continue
        if getattr(tokenizer, 'chat_template', None):
            text = tokenizer.apply_chat_template(
                [{'role': 'user', 'content': row['prompt']},
                 {'role': 'assistant', 'content': row['response']}],
                tokenize=False)
        else:
            text = '%s\n%s' % (row['prompt'], row['response'])
        rendered.append({'text': text})
    return rendered


def trainer_tokenizer_kwargs(trainer_cls, tokenizer):
    params = inspect.signature(trainer_cls.__init__).parameters
    if 'processing_class' in params:
        return {'processing_class': tokenizer}
    if 'tokenizer' in params:
        return {'tokenizer': tokenizer}
    raise TypeError('%s.__init__ 不接受 tokenizer/processing_class 参数' % trainer_cls.__name__)


def finish_training(trainer, tokenizer, args):
    os.makedirs(args.output_dir, exist_ok=True)
    if args.merge_lora:
        merged = trainer.model.merge_and_unload()
        merged.save_pretrained(args.output_dir)
    else:
        trainer.model.save_pretrained(args.output_dir)
    tokenizer.save_pretrained(args.output_dir)
    print('saved distillation model to %s (merge_lora=%s)'
          % (args.output_dir, args.merge_lora), flush=True)


def run_sft(args):
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoTokenizer
    from trl import SFTConfig, SFTTrainer
    rows = load_distill_dataset(args.dataset)
    tokenizer = AutoTokenizer.from_pretrained(args.student_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    dataset = Dataset.from_list(render_dataset(rows, tokenizer))
    trainer = SFTTrainer(
        model=args.student_model,
        args=SFTConfig(**build_sft_config(args)),
        train_dataset=dataset,
        peft_config=LoraConfig(**build_lora_config(args)),
        **trainer_tokenizer_kwargs(SFTTrainer, tokenizer),
    )
    trainer.train()
    finish_training(trainer, tokenizer, args)


def run_kd(args):
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import GKDConfig, GKDTrainer
    rows = load_distill_dataset(args.dataset)
    tokenizer = AutoTokenizer.from_pretrained(args.student_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    dataset = Dataset.from_list(render_dataset(rows, tokenizer))
    teacher = AutoModelForCausalLM.from_pretrained(
        args.teacher_model, torch_dtype='auto', device_map='auto', trust_remote_code=True)
    trainer = GKDTrainer(
        model=args.student_model,
        teacher_model=teacher,
        args=GKDConfig(**build_gkd_config(args)),
        train_dataset=dataset,
        peft_config=LoraConfig(**build_lora_config(args)),
        **trainer_tokenizer_kwargs(GKDTrainer, tokenizer),
    )
    trainer.train()
    finish_training(trainer, tokenizer, args)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.student_model:
        raise ValueError('--student_model 不能为空')
    if not args.dataset:
        raise ValueError('--dataset 不能为空')
    if args.method == 'kd' and not args.teacher_model:
        raise ValueError('kd 模式必须提供 --teacher_model')
    os.makedirs(args.output_dir, exist_ok=True)
    print('model-distillation method=%s student=%s' % (args.method, args.student_model), flush=True)
    if args.method == 'kd':
        run_kd(args)
    else:
        run_sft(args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
