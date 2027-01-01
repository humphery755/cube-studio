# -*- coding: utf-8 -*-
"""大模型量化入口（start.py）。

--job 选择上游量化引擎（均为成熟开源项目，本脚本只做参数适配与调度）：
- gptq        -> GPTQModel（Apache-2.0）
- awq         -> AutoAWQ（MIT）
- gguf        -> llama.cpp convert_hf_to_gguf.py（MIT）
- hf_quantize -> llm-compressor oneshot（Apache-2.0，W4A16/W8A8）
"""
import argparse
import os
import subprocess
import sys

JOBS = ['gptq', 'awq', 'gguf', 'hf_quantize']
QUANTIZATION_CHOICES = ['2', '3', '4', '8', '4bit', '8bit',
                        'q3_K_M', 'q3_K_L', 'q4_K_S', 'q4_K_M', 'q5_K_M', 'q8_0']
GGUF_OUTTYPES = ['q3_K_M', 'q3_K_L', 'q4_K_S', 'q4_K_M', 'q5_K_M', 'q8_0']

# 在线校准数据（wikitext-2-raw-v1）拉取失败时的内置中文样本（业务降级，日志 WARNING）
BUILTIN_CALIBRATION_SAMPLES = [
    '人工智能是计算机科学的一个分支，它企图了解智能的实质，并生产出一种新的能以人类智能相似的方式做出反应的智能机器。',
    '机器学习是人工智能的一个子领域，研究如何使计算机从数据中自动学习规律并改进性能。',
    '深度学习是机器学习的一种方法，基于人工神经网络进行表示学习和特征提取。',
    '大语言模型通过在大规模文本语料上进行自监督预训练，获得通用的语言理解与生成能力。',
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
    parser = argparse.ArgumentParser(description='大模型量化（gptq/awq/gguf/hf_quantize）')
    parser.add_argument('--job', type=str, default='hf_quantize', choices=JOBS, help='量化方式')
    parser.add_argument('--model_path', type=str, default='', help='待量化模型路径')
    parser.add_argument('--quantization', type=str, default='4bit', choices=QUANTIZATION_CHOICES,
                        help='量化位数/GGUF 量化类型（按 job 选择）')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='量化后模型导出目录')
    parser.add_argument('--group_size', type=int, default=128, help='GPTQ/AWQ 分组大小')
    parser.add_argument('--num_samples', type=int, default=128, help='校准样本数')
    parser.add_argument('--trust_remote_code', type=str2bool, default=True)
    return parser


def resolve_bits(quantization):
    """把 2/3/4/8/4bit/8bit 归一化为整型位数。"""
    mapping = {'2': 2, '3': 3, '4': 4, '8': 8, '4bit': 4, '8bit': 8}
    if quantization not in mapping:
        raise ValueError('无法解析量化位数: %s' % quantization)
    return mapping[quantization]


def build_awq_quant_config(args, bits):
    """AutoAWQ 量化配置（仅支持 4bit）。"""
    if bits != 4:
        raise ValueError('AutoAWQ 仅支持 4bit 量化，当前 --quantization=%s' % args.quantization)
    return {
        'zero_point': True,
        'q_group_size': args.group_size,
        'w_bit': 4,
        'version': 'GEMM',
    }


def resolve_compressor_scheme(quantization):
    """hf_quantize（llm-compressor）方案映射。"""
    bits = resolve_bits(quantization)
    if bits == 4:
        return 'W4A16'
    if bits == 8:
        return 'W8A8'
    raise ValueError('hf_quantize 仅支持 4bit(W4A16)/8bit(W8A8)，当前 %s' % quantization)


def llama_cpp_dir():
    return os.environ.get('LLAMA_CPP_DIR', '/opt/llama.cpp')


def build_gguf_command(args):
    """llama.cpp GGUF 转换命令。"""
    if args.quantization not in GGUF_OUTTYPES:
        raise ValueError('gguf 量化仅支持 %s，当前 %s' % ('/'.join(GGUF_OUTTYPES), args.quantization))
    if not args.model_path:
        raise ValueError('--model_path 不能为空')
    script = os.path.join(llama_cpp_dir(), 'convert_hf_to_gguf.py')
    outfile = os.path.join(args.output_dir, 'model-%s.gguf' % args.quantization.lower())
    return [sys.executable, script, args.model_path,
            '--outfile', outfile, '--outtype', args.quantization]


def select_calibration_texts(rows, num_samples):
    """从校准语料中筛选非空长文本并截断到 num_samples。"""
    texts = [str(row).strip() for row in rows if row is not None and len(str(row).strip()) > 100]
    if not texts:
        texts = list(BUILTIN_CALIBRATION_SAMPLES)
    return (texts * ((num_samples // len(texts)) + 1))[:num_samples]


def load_calibration_texts(num_samples):
    """加载 wikitext-2-raw-v1 校准文本；拉取失败退回内置中文样本（业务降级）。"""
    from datasets import load_dataset
    try:
        dataset = load_dataset('wikitext', 'wikitext-2-raw-v1', split='train')
        rows = dataset['text'][:max(num_samples * 20, 1000)]
        return select_calibration_texts(rows, num_samples)
    except (OSError, ConnectionError, ValueError, RuntimeError) as exc:
        print('WARNING: wikitext-2-raw-v1 拉取失败（%s），改用内置中文校准样本' % exc, flush=True)
        return select_calibration_texts(BUILTIN_CALIBRATION_SAMPLES, num_samples)


def run_gptq(args, bits):
    """GPTQModel 量化（兼容新版 Quantize API 与旧版 GPTQModel.load API）。"""
    import torch
    import gptqmodel
    texts = load_calibration_texts(args.num_samples)
    if hasattr(gptqmodel, 'Quantize') and hasattr(gptqmodel, 'GPTQConfig'):
        from gptqmodel import GPTQConfig, Quantize, BACKEND, PlacementConfig, DtypeConfig
        qcfg = GPTQConfig(bits=bits, group_size=args.group_size)
        job = Quantize(
            qcfg, model=args.model_path, data=texts,
            placement=PlacementConfig(device='cuda:0'),
            dtypes=DtypeConfig(compute=torch.float16),
        )
        job.Run(backend=BACKEND.AUTO).save(args.output_dir)
        return
    from gptqmodel import GPTQModel, QuantizeConfig
    model = GPTQModel.load(args.model_path, QuantizeConfig(bits=bits, group_size=args.group_size))
    model.quantize(texts)
    model.save(args.output_dir)


def run_awq(args, bits):
    """AutoAWQ 量化。"""
    from awq import AutoAWQForCausalLM
    from transformers import AutoTokenizer
    model = AutoAWQForCausalLM.from_pretrained(
        args.model_path, trust_remote_code=args.trust_remote_code)
    tokenizer = AutoTokenizer.from_pretrained(
        args.model_path, trust_remote_code=args.trust_remote_code)
    model.quantize(tokenizer, quant_config=build_awq_quant_config(args, bits))
    model.save_quantized(args.output_dir)


def run_gguf(args):
    """llama.cpp GGUF 转换。"""
    cmd = build_gguf_command(args)
    print('run llama.cpp convert: %s' % ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def run_hf_quantize(args):
    """llm-compressor oneshot 量化（W4A16/W8A8）。"""
    from datasets import Dataset
    from llmcompressor.modifiers.quantization import GPTQModifier, QuantizationModifier
    from llmcompressor.transformers import oneshot
    from transformers import AutoModelForCausalLM, AutoTokenizer
    scheme = resolve_compressor_scheme(args.quantization)
    tokenizer = AutoTokenizer.from_pretrained(
        args.model_path, trust_remote_code=args.trust_remote_code)
    model = AutoModelForCausalLM.from_pretrained(
        args.model_path, torch_dtype='auto', trust_remote_code=args.trust_remote_code)
    texts = load_calibration_texts(args.num_samples)
    dataset = Dataset.from_list([{'text': text} for text in texts])
    if scheme == 'W4A16':
        recipe = GPTQModifier(targets='Linear', scheme=scheme, ignore=['lm_head'])
    else:
        recipe = QuantizationModifier(targets='Linear', scheme=scheme, ignore=['lm_head'])
    oneshot(model=model, tokenizer=tokenizer, recipe=recipe, dataset=dataset,
            num_calibration_samples=len(texts), max_seq_length=2048)
    os.makedirs(args.output_dir, exist_ok=True)
    model.save_pretrained(args.output_dir)
    tokenizer.save_pretrained(args.output_dir)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.model_path:
        raise ValueError('--model_path 不能为空')
    os.makedirs(args.output_dir, exist_ok=True)
    print('llm-quantization job=%s quantization=%s model=%s'
          % (args.job, args.quantization, args.model_path), flush=True)
    if args.job == 'gguf':
        run_gguf(args)
    elif args.job == 'gptq':
        run_gptq(args, resolve_bits(args.quantization))
    elif args.job == 'awq':
        run_awq(args, resolve_bits(args.quantization))
    elif args.job == 'hf_quantize':
        run_hf_quantize(args)
    else:
        raise ValueError('未知 --job: %s' % args.job)
    return 0


if __name__ == '__main__':
    sys.exit(main())
