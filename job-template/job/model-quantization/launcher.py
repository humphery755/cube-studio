# -*- coding: utf-8 -*-
"""模型量化算子入口（launcher.py）。

--method 选择上游量化引擎（成熟开源项目，本脚本只做参数适配与调度）：
- gptq  -> GPTQModel（Apache-2.0，GPTQ 校准量化）
- rtn   -> llm-compressor（Apache-2.0，round-to-nearest 权重量化）
- awq   -> AutoAWQ（MIT，4bit）
- fp8   -> llm-compressor（Apache-2.0，FP8 W8A8）
- int8  -> llm-compressor（Apache-2.0，INT8 W8A8）
- gguf  -> llama.cpp convert_hf_to_gguf.py（MIT）
"""
import argparse
import json
import os
import subprocess
import sys

METHODS = ['gptq', 'rtn', 'awq', 'fp8', 'int8', 'gguf']
GGUF_OUTTYPES = ['q3_K_M', 'q3_K_L', 'q4_K_S', 'q4_K_M', 'q5_K_M', 'q8_0']
BUILTIN_CALIBRATION_SAMPLES = [
    '人工智能是计算机科学的一个分支，研究如何让机器具备类似人类的智能行为。',
    '机器学习通过数据驱动的方式让模型自动发现规律，并用于预测和决策。',
    '深度学习使用多层神经网络从海量数据中学习表示，是当前大模型的基础。',
    '模型量化通过降低权重或激活的数值精度来减少显存占用并提升推理速度。',
]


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
    parser = argparse.ArgumentParser(description='模型量化')
    parser.add_argument('--model_path', type=str, default='', help='待量化模型路径')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='量化模型输出目录')
    parser.add_argument('--method', type=str, default='gptq', choices=METHODS, help='量化方法')
    parser.add_argument('--bits', type=str, default='4', choices=['2', '3', '4', '8'], help='量化位数')
    parser.add_argument('--group_size', type=int, default=128, help='分组大小')
    parser.add_argument('--dataset', type=str, default='wikitext',
                        help='校准数据集（wikitext 或本地 txt/jsonl 路径）')
    parser.add_argument('--num_samples', type=int, default=128, help='校准样本数')
    parser.add_argument('--seq_len', type=int, default=2048, help='校准序列长度')
    parser.add_argument('--trust_remote_code', type=str2bool, default=True)
    parser.add_argument('--gguf_outtype', type=str, default='q4_K_M', choices=GGUF_OUTTYPES)
    parser.add_argument('--device', type=str, default='cuda', help='模型所在设备')
    return parser


def resolve_bits(bits):
    value = int(bits)
    if value not in (2, 3, 4, 8):
        raise ValueError('不支持的量化位数: %s' % bits)
    return value


def build_awq_config(args):
    """AutoAWQ 配置（仅支持 4bit）。"""
    bits = resolve_bits(args.bits)
    if bits != 4:
        raise ValueError('AutoAWQ 仅支持 4bit，当前 --bits=%s' % args.bits)
    return {'zero_point': True, 'q_group_size': args.group_size, 'w_bit': 4, 'version': 'GEMM'}


def resolve_compressor_recipe(method, bits):
    """llm-compressor 方案：返回 (modifier 类型, scheme)。"""
    bits = resolve_bits(bits)
    if method == 'fp8':
        return 'QuantizationModifier', 'FP8'
    if method == 'int8':
        return 'QuantizationModifier', 'W8A8'
    if method == 'rtn':
        if bits == 4:
            return 'QuantizationModifier', 'W4A16'
        if bits == 8:
            return 'QuantizationModifier', 'W8A16'
        raise ValueError('rtn 仅支持 4bit/8bit，当前 %s' % bits)
    raise ValueError('method=%s 不使用 llm-compressor' % method)


def llama_cpp_dir():
    return os.environ.get('LLAMA_CPP_DIR', '/opt/llama.cpp')


def build_gguf_command(args):
    if not args.model_path:
        raise ValueError('--model_path 不能为空')
    script = os.path.join(llama_cpp_dir(), 'convert_hf_to_gguf.py')
    outfile = os.path.join(args.output_dir, 'model-%s.gguf' % args.gguf_outtype.lower())
    return [sys.executable, script, args.model_path,
            '--outfile', outfile, '--outtype', args.gguf_outtype]


def select_calibration_texts(rows, num_samples):
    texts = [str(row).strip() for row in rows if row is not None and len(str(row).strip()) > 100]
    if not texts:
        texts = list(BUILTIN_CALIBRATION_SAMPLES)
    return (texts * ((num_samples // len(texts)) + 1))[:num_samples]


def load_local_dataset(path, num_samples):
    """本地 txt / jsonl 校准语料。"""
    if not os.path.isfile(path):
        raise FileNotFoundError('本地校准数据集不存在: %s' % path)
    texts = []
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            if path.endswith('.jsonl'):
                row = json.loads(line)
                if isinstance(row, dict):
                    line = row.get('text') or row.get('prompt') or ''
            if line:
                texts.append(line)
    if not texts:
        raise ValueError('校准数据集为空: %s' % path)
    return select_calibration_texts(texts, num_samples)


def load_calibration_texts(args):
    """按 --dataset 加载校准语料；wikitext 在线拉取失败退回内置中文样本（业务降级）。"""
    if args.dataset and args.dataset != 'wikitext':
        return load_local_dataset(args.dataset, args.num_samples)
    from datasets import load_dataset
    try:
        dataset = load_dataset('wikitext', 'wikitext-2-raw-v1', split='train')
        rows = dataset['text'][:max(args.num_samples * 20, 1000)]
        return select_calibration_texts(rows, args.num_samples)
    except (OSError, ConnectionError, ValueError, RuntimeError) as exc:
        print('WARNING: wikitext-2-raw-v1 拉取失败（%s），改用内置中文校准样本' % exc, flush=True)
        return select_calibration_texts(BUILTIN_CALIBRATION_SAMPLES, args.num_samples)


def run_gptq(args):
    """GPTQModel 量化（兼容新版 Quantize API 与旧版 GPTQModel.load API）。"""
    import torch
    import gptqmodel
    bits = resolve_bits(args.bits)
    texts = load_calibration_texts(args)
    if hasattr(gptqmodel, 'Quantize') and hasattr(gptqmodel, 'GPTQConfig'):
        from gptqmodel import GPTQConfig, Quantize, BACKEND, PlacementConfig, DtypeConfig
        qcfg = GPTQConfig(bits=bits, group_size=args.group_size)
        job = Quantize(qcfg, model=args.model_path, data=texts,
                       placement=PlacementConfig(device=args.device),
                       dtypes=DtypeConfig(compute=torch.float16))
        job.Run(backend=BACKEND.AUTO).save(args.output_dir)
        return
    from gptqmodel import GPTQModel, QuantizeConfig
    model = GPTQModel.load(args.model_path,
                           QuantizeConfig(bits=bits, group_size=args.group_size))
    model.quantize(texts)
    model.save(args.output_dir)


def run_awq(args):
    from awq import AutoAWQForCausalLM
    from transformers import AutoTokenizer
    model = AutoAWQForCausalLM.from_pretrained(
        args.model_path, trust_remote_code=args.trust_remote_code)
    tokenizer = AutoTokenizer.from_pretrained(
        args.model_path, trust_remote_code=args.trust_remote_code)
    model.quantize(tokenizer, quant_config=build_awq_config(args))
    model.save_quantized(args.output_dir)


def run_compressor(args):
    """llm-compressor oneshot（rtn/fp8/int8）。"""
    from datasets import Dataset
    import llmcompressor.modifiers.quantization as quantization_modifiers
    from llmcompressor.transformers import oneshot
    from transformers import AutoModelForCausalLM, AutoTokenizer
    modifier_name, scheme = resolve_compressor_recipe(args.method, args.bits)
    modifier_cls = getattr(quantization_modifiers, modifier_name)
    tokenizer = AutoTokenizer.from_pretrained(
        args.model_path, trust_remote_code=args.trust_remote_code)
    model = AutoModelForCausalLM.from_pretrained(
        args.model_path, torch_dtype='auto', trust_remote_code=args.trust_remote_code)
    texts = load_calibration_texts(args)
    dataset = Dataset.from_list([{'text': text} for text in texts])
    recipe = modifier_cls(targets='Linear', scheme=scheme, ignore=['lm_head'])
    oneshot(model=model, tokenizer=tokenizer, recipe=recipe, dataset=dataset,
            num_calibration_samples=len(texts), max_seq_length=args.seq_len)
    os.makedirs(args.output_dir, exist_ok=True)
    model.save_pretrained(args.output_dir)
    tokenizer.save_pretrained(args.output_dir)


def run_gguf(args):
    cmd = build_gguf_command(args)
    print('run llama.cpp convert: %s' % ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.model_path:
        raise ValueError('--model_path 不能为空')
    os.makedirs(args.output_dir, exist_ok=True)
    print('model-quantization method=%s bits=%s model=%s'
          % (args.method, args.bits, args.model_path), flush=True)
    if args.method == 'gptq':
        run_gptq(args)
    elif args.method == 'awq':
        run_awq(args)
    elif args.method == 'gguf':
        run_gguf(args)
    elif args.method in ('rtn', 'fp8', 'int8'):
        run_compressor(args)
    else:
        raise ValueError('未知 --method: %s' % args.method)
    return 0


if __name__ == '__main__':
    sys.exit(main())
