# -*- coding: utf-8 -*-
"""硬标签知识蒸馏 / 知识蒸馏入口（start.py）。

上游项目：huggingface/trl（Apache-2.0）+ transformers + peft（Apache-2.0）。
- HardDistillation：教师模型（transformers.generate）合成数据 -> 词数过滤 -> TRL SFTTrainer 蒸馏学生模型；
- KnowledgeDistillation：TRL GKDTrainer（teacher/student 概率分布蒸馏，lambda_kd / tau）。
本脚本只做参数适配、数据组装与上游 Trainer 调用，不实现蒸馏损失算法。
"""
import argparse
import inspect
import json
import os
import re
import sys

DISTILL_TYPES = ['HardDistillation', 'KnowledgeDistillation']
DEFAULT_PROMPTS_FILE = '/app/default_prompts.txt'
DEFAULT_DATA_PATH = '/app/distillation.jsonl'
CJK_PATTERN = re.compile(r'[\u4e00-\u9fff]')
WORD_PATTERN = re.compile(r'[A-Za-z0-9]+')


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
    parser = argparse.ArgumentParser(description='硬标签蒸馏 / 知识蒸馏（TRL）')
    parser.add_argument('--type', type=str, default='HardDistillation', choices=DISTILL_TYPES)
    parser.add_argument('--teacher_model_path_or_name', type=str, default='', help='教师模型 HF 名或本地路径')
    parser.add_argument('--student_model_path_or_name', type=str, default='', help='学生模型 HF 名或本地路径')
    parser.add_argument('--student_template', type=str, default='', help='学生模型对话模板（如 qwen、deepseek）')
    parser.add_argument('--out_model_path', type=str, default='/mnt/output', help='输出目录（LoRA 或合并权重）')
    parser.add_argument('--default_prompts_file_name', type=str, default=DEFAULT_PROMPTS_FILE,
                        help='硬标签蒸馏提示词文件')
    parser.add_argument('--epochs', type=int, default=10)
    parser.add_argument('--num', type=int, default=30, help='数据生成/采样条数')
    parser.add_argument('--max_new_tokens', type=int, default=2048)
    parser.add_argument('--temperature', type=float, default=0.7)
    parser.add_argument('--top_p', type=float, default=0.95)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--min_words', type=int, default=16, help='样本最少词数')
    parser.add_argument('--max_words', type=int, default=4096, help='样本最多词数')
    parser.add_argument('--data_path', type=str, default=DEFAULT_DATA_PATH,
                        help='[知识蒸馏] 数据集路径（jsonl）')
    parser.add_argument('--lambda_kd', type=float, default=0.5, help='KD 与 CE 混合权重')
    parser.add_argument('--tau', type=float, default=2.0, help='蒸馏温度')
    parser.add_argument('--merge_lora', type=str2bool, default=False, help='训练后合并 LoRA 权重')
    return parser


def count_words(text):
    """中英混合词数：CJK 逐字计数 + 英文/数字按词计数。"""
    if not text:
        return 0
    cjk = len(CJK_PATTERN.findall(text))
    latin = len(WORD_PATTERN.findall(CJK_PATTERN.sub(' ', text)))
    return cjk + latin


def filter_generated_samples(pairs, min_words, max_words):
    """按词数过滤 (prompt, response) 样本。"""
    kept = []
    for prompt, response in pairs:
        words = count_words(response)
        if min_words <= words <= max_words:
            kept.append((prompt, response))
    return kept


def load_prompt_lines(path):
    """读取提示词文件：txt 每行一条，或 jsonl 取 prompt/instruction/text 字段。"""
    if not path or not os.path.isfile(path):
        raise FileNotFoundError('提示词文件不存在: %s' % path)
    prompts = []
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if line.startswith('{'):
                row = json.loads(line)
                text = row.get('prompt') or row.get('instruction') or row.get('text')
                if text:
                    prompts.append(text)
                continue
            prompts.append(line)
    if not prompts:
        raise ValueError('提示词文件为空: %s' % path)
    return prompts


def load_jsonl_dataset(path):
    """读取知识蒸馏 jsonl 数据集，返回 [{'prompt':..., 'response':...}]。"""
    if not path or not os.path.isfile(path):
        raise FileNotFoundError('数据集不存在: %s' % path)
    rows = []
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            prompt = row.get('prompt') or row.get('instruction') or row.get('question')
            response = row.get('response') or row.get('output') or row.get('answer') or row.get('text')
            if not prompt or not response:
                raise ValueError('数据集行缺少 prompt/response 字段: %s' % line[:120])
            rows.append({'prompt': prompt, 'response': response})
    if not rows:
        raise ValueError('数据集为空: %s' % path)
    return rows


def build_messages(prompt):
    return [{'role': 'user', 'content': prompt}]


def build_generation_kwargs(args):
    """教师模型生成参数（transformers.generate）。"""
    return {
        'max_new_tokens': args.max_new_tokens,
        'temperature': args.temperature,
        'top_p': args.top_p,
        'do_sample': True,
    }


def build_lora_config():
    """学生模型 LoRA 配置（peft LoraConfig 参数）。"""
    return {
        'r': 8,
        'lora_alpha': 16,
        'lora_dropout': 0.05,
        'target_modules': 'all-linear',
        'task_type': 'CAUSAL_LM',
    }


def build_sft_config_kwargs(args):
    return {
        'output_dir': args.out_model_path,
        'num_train_epochs': args.epochs,
        'learning_rate': 5e-5,
        'per_device_train_batch_size': 1,
        'gradient_accumulation_steps': 4,
        'logging_steps': 10,
        'seed': args.seed,
        'report_to': 'none',
    }


def build_gkd_config_kwargs(args):
    return {
        'output_dir': args.out_model_path,
        'num_train_epochs': args.epochs,
        'learning_rate': 5e-5,
        'per_device_train_batch_size': 1,
        'gradient_accumulation_steps': 4,
        'logging_steps': 10,
        'seed': args.seed,
        'report_to': 'none',
        'lmbda': args.lambda_kd,
        'temperature': args.tau,
    }


def trainer_tokenizer_kwargs(trainer_cls, tokenizer):
    """兼容 TRL 新旧版 Trainer 的 tokenizer 参数名（processing_class / tokenizer）。"""
    params = inspect.signature(trainer_cls.__init__).parameters
    if 'processing_class' in params:
        return {'processing_class': tokenizer}
    if 'tokenizer' in params:
        return {'tokenizer': tokenizer}
    raise TypeError('%s.__init__ 不接受 tokenizer/processing_class 参数' % trainer_cls.__name__)


def _render_teacher_prompt(tokenizer, prompt):
    if getattr(tokenizer, 'chat_template', None):
        return tokenizer.apply_chat_template(
            build_messages(prompt), tokenize=False, add_generation_prompt=True)
    return prompt


def run_hard_distillation(args):
    """教师生成数据 -> 词数过滤 -> TRL SFTTrainer 微调学生模型。"""
    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    prompts = load_prompt_lines(args.default_prompts_file_name)[:args.num]
    teacher_tok = AutoTokenizer.from_pretrained(
        args.teacher_model_path_or_name, trust_remote_code=True)
    teacher = AutoModelForCausalLM.from_pretrained(
        args.teacher_model_path_or_name, torch_dtype='auto', device_map='auto',
        trust_remote_code=True)
    gen_kwargs = build_generation_kwargs(args)
    pairs = []
    for prompt in prompts:
        inputs = teacher_tok(
            _render_teacher_prompt(teacher_tok, prompt), return_tensors='pt').to(teacher.device)
        with torch.no_grad():
            outputs = teacher.generate(**inputs, **gen_kwargs)
        response = teacher_tok.decode(
            outputs[0][inputs['input_ids'].shape[1]:], skip_special_tokens=True).strip()
        pairs.append((prompt, response))
    kept = filter_generated_samples(pairs, args.min_words, args.max_words)
    if not kept:
        raise ValueError('硬标签蒸馏过滤后无可用样本（检查 --min_words/--max_words/%d 条生成）'
                         % len(pairs))
    os.makedirs(args.out_model_path, exist_ok=True)
    data_file = os.path.join(args.out_model_path, 'distilled_data.jsonl')
    with open(data_file, 'w', encoding='utf-8') as handle:
        for prompt, response in kept:
            handle.write(json.dumps({'prompt': prompt, 'response': response},
                                    ensure_ascii=False) + '\n')
    student_tok = AutoTokenizer.from_pretrained(
        args.student_model_path_or_name, trust_remote_code=True)
    if student_tok.pad_token is None:
        student_tok.pad_token = student_tok.eos_token
    rows = []
    for prompt, response in kept:
        if getattr(student_tok, 'chat_template', None):
            text = student_tok.apply_chat_template(
                [{'role': 'user', 'content': prompt}, {'role': 'assistant', 'content': response}],
                tokenize=False)
        else:
            text = '%s\n%s' % (prompt, response)
        rows.append({'text': text})
    dataset = Dataset.from_list(rows)
    config = SFTConfig(**build_sft_config_kwargs(args))
    trainer = SFTTrainer(
        model=args.student_model_path_or_name,
        args=config,
        train_dataset=dataset,
        peft_config=LoraConfig(**build_lora_config()),
        **trainer_tokenizer_kwargs(SFTTrainer, student_tok),
    )
    trainer.train()
    finish_training(trainer, student_tok, args)


def run_knowledge_distillation(args):
    """TRL GKDTrainer：教师/学生分布蒸馏。"""
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import GKDConfig, GKDTrainer

    rows = load_jsonl_dataset(args.data_path)
    student_tok = AutoTokenizer.from_pretrained(
        args.student_model_path_or_name, trust_remote_code=True)
    if student_tok.pad_token is None:
        student_tok.pad_token = student_tok.eos_token
    texts = []
    for row in rows[:args.num]:
        if getattr(student_tok, 'chat_template', None):
            text = student_tok.apply_chat_template(
                [{'role': 'user', 'content': row['prompt']},
                 {'role': 'assistant', 'content': row['response']}],
                tokenize=False)
        else:
            text = '%s\n%s' % (row['prompt'], row['response'])
        texts.append({'text': text})
    dataset = Dataset.from_list(texts)
    teacher = AutoModelForCausalLM.from_pretrained(
        args.teacher_model_path_or_name, torch_dtype='auto', device_map='auto',
        trust_remote_code=True)
    config = GKDConfig(**build_gkd_config_kwargs(args))
    trainer = GKDTrainer(
        model=args.student_model_path_or_name,
        teacher_model=teacher,
        args=config,
        train_dataset=dataset,
        peft_config=LoraConfig(**build_lora_config()),
        **trainer_tokenizer_kwargs(GKDTrainer, student_tok),
    )
    trainer.train()
    finish_training(trainer, student_tok, args)


def finish_training(trainer, tokenizer, args):
    """保存 LoRA 适配器，或按 --merge_lora 合并后保存完整权重。"""
    os.makedirs(args.out_model_path, exist_ok=True)
    if args.merge_lora:
        merged = trainer.model.merge_and_unload()
        merged.save_pretrained(args.out_model_path)
    else:
        trainer.model.save_pretrained(args.out_model_path)
    tokenizer.save_pretrained(args.out_model_path)
    print('saved distillation model to %s (merge_lora=%s)'
          % (args.out_model_path, args.merge_lora), flush=True)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.teacher_model_path_or_name or not args.student_model_path_or_name:
        raise ValueError('--teacher_model_path_or_name 与 --student_model_path_or_name 不能为空')
    print('llm-distillation type=%s teacher=%s student=%s'
          % (args.type, args.teacher_model_path_or_name, args.student_model_path_or_name),
          flush=True)
    if args.type == 'HardDistillation':
        run_hard_distillation(args)
    else:
        run_knowledge_distillation(args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
