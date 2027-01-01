# -*- coding: utf-8 -*-
"""AIGC 文生图入口（start.py）。

上游项目：huggingface/diffusers（Apache-2.0，AutoPipelineForText2Image）。
本脚本只做参数适配、随机种子与批切分、采样器选择与图片落盘，不实现扩散模型算法。
"""
import argparse
import os
import random
import sys

SCHEDULERS = ['default', 'euler', 'dpmpp_2m', 'ddim']
SCHEDULER_CLASSES = {
    'default': None,
    'euler': 'EulerDiscreteScheduler',
    'dpmpp_2m': 'DPMSolverMultistepScheduler',
    'ddim': 'DDIMScheduler',
}
DTYPES = ['float16', 'bfloat16', 'float32']
DEVICES = ['cuda', 'cpu']
IMAGE_FORMATS = ['png', 'jpg', 'webp']


def build_parser():
    parser = argparse.ArgumentParser(description='diffusers 文生图 AIGC')
    parser.add_argument('--model_path', type=str, default='', help='diffusers 模型路径或 HF 模型名')
    parser.add_argument('--prompt', type=str, default='', help='正向提示词')
    parser.add_argument('--negative_prompt', type=str, default='', help='负向提示词')
    parser.add_argument('--output_dir', type=str, default='/mnt/output', help='图片输出目录')
    parser.add_argument('--num_images', type=int, default=4, help='生成图片总数')
    parser.add_argument('--width', type=int, default=1024)
    parser.add_argument('--height', type=int, default=1024)
    parser.add_argument('--num_inference_steps', type=int, default=30)
    parser.add_argument('--guidance_scale', type=float, default=7.5)
    parser.add_argument('--seed', type=int, default=-1, help='随机种子，<0 时随机生成')
    parser.add_argument('--batch_size', type=int, default=1, help='单次 pipeline 批大小')
    parser.add_argument('--scheduler', type=str, default='default', choices=SCHEDULERS)
    parser.add_argument('--dtype', type=str, default='float16', choices=DTYPES)
    parser.add_argument('--device', type=str, default='cuda', choices=DEVICES)
    parser.add_argument('--image_format', type=str, default='png', choices=IMAGE_FORMATS)
    return parser


def resolve_seed(seed):
    if seed >= 0:
        return int(seed)
    return random.SystemRandom().randrange(0, 2 ** 31 - 1)


def batch_plan(num_images, batch_size):
    """把 num_images 按 batch_size 切分为若干批：[4,4,2]。"""
    if num_images <= 0:
        raise ValueError('--num_images 必须为正整数')
    if batch_size <= 0:
        raise ValueError('--batch_size 必须为正整数')
    plan = []
    remaining = num_images
    while remaining > 0:
        current = min(batch_size, remaining)
        plan.append(current)
        remaining -= current
    return plan


def build_pipeline_kwargs(args):
    kwargs = {
        'prompt': args.prompt,
        'num_inference_steps': args.num_inference_steps,
        'guidance_scale': args.guidance_scale,
        'width': args.width,
        'height': args.height,
    }
    if args.negative_prompt:
        kwargs['negative_prompt'] = args.negative_prompt
    return kwargs


def batch_seed(seed, start_index):
    return seed + start_index


def output_filename(seed, index, image_format):
    return 'image_%d_%03d.%s' % (seed, index, image_format)


def _load_pipeline(args):
    import diffusers
    import torch
    dtype = getattr(torch, args.dtype)
    pipeline = diffusers.AutoPipelineForText2Image.from_pretrained(
        args.model_path, torch_dtype=dtype)
    if args.scheduler != 'default':
        scheduler_cls = getattr(diffusers, SCHEDULER_CLASSES[args.scheduler])
        pipeline.scheduler = scheduler_cls.from_config(pipeline.scheduler.config)
    pipeline = pipeline.to(args.device)
    pipeline.set_progress_bar_config(disable=False)
    return pipeline


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.model_path:
        raise ValueError('--model_path 不能为空')
    if not args.prompt:
        raise ValueError('--prompt 不能为空')
    seed = resolve_seed(args.seed)
    plan = batch_plan(args.num_images, args.batch_size)
    os.makedirs(args.output_dir, exist_ok=True)
    import torch
    pipeline = _load_pipeline(args)
    kwargs = build_pipeline_kwargs(args)
    index = 0
    for batch_index, size in enumerate(plan):
        generator = torch.Generator(device=args.device).manual_seed(
            batch_seed(seed, index))
        images = pipeline(num_images=size, generator=generator, **kwargs).images
        for image in images:
            path = os.path.join(args.output_dir, output_filename(seed, index, args.image_format))
            if args.image_format != 'png':
                image = image.convert('RGB')
            image.save(path)
            print('saved image: %s' % path, flush=True)
            index += 1
    print('aigc finished %d images (seed=%d) -> %s' % (index, seed, args.output_dir), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
