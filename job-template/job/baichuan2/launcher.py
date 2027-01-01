# -*- coding: utf-8 -*-
"""Baichuan2 微调 launcher：提交 Volcano Job，微调命令走 DeepSpeed 官方 CLI。"""
import argparse
import os
import sys

_BASE_DIR = os.path.dirname(os.path.realpath(__file__))
for _path in (_BASE_DIR, os.path.abspath(os.path.join(_BASE_DIR, '..', '..'))):
    if _path not in sys.path:
        sys.path.append(_path)

from job.pkgs.distributed_launcher import (
    VOLCANO_CRD_INFO,
    VOLCANO_SUCCESS_STATUSES,
    build_volcano_job,
    launch_job,
    load_context,
    make_job_name,
    resolve_volumes,
)

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/baichuan2:20270101'
JOB_PREFIX = 'baichuan2'


def build_job(args, ctx, name):
    num_workers = int(args.num_worker)
    return build_volcano_job(
        name=name,
        ctx=ctx,
        tasks=[{
            'name': 'worker',
            'replicas': num_workers,
            'image': args.work_images or DEFAULT_IMAGE,
            'working_dir': args.working_dir,
            'command': args.command,
        }],
        min_available=num_workers,
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser('baichuan2 launcher')
    parser.add_argument('--work_images', type=str, default=DEFAULT_IMAGE,
                        help='worker 运行镜像（需包含 PyTorch/DeepSpeed/transformers），默认使用本算子镜像')
    parser.add_argument('--working_dir', type=str, default='/root/baichuan2/fine-tune/', required=True,
                        help='微调代码（fine-tune.py）所在目录')
    parser.add_argument('--command', type=str, required=True,
                        default='deepspeed fine-tune.py --report_to none --save_strategy epoch --lr_scheduler_type constant',
                        help='微调启动命令（多机场景在命令内按 VC_WORKER_HOSTS 生成 deepspeed hostfile）')
    parser.add_argument('--num_worker', type=int, default=2,
                        help='分布式 worker 数量（每节点一个 worker）')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    print('%s args: %s' % (__file__, args), flush=True)
    ctx = load_context()
    resolve_volumes(ctx)
    name = make_job_name(JOB_PREFIX, ctx.get('pipeline_name', ''))
    body = build_job(args, ctx, name)
    return launch_job(VOLCANO_CRD_INFO, name, body, VOLCANO_SUCCESS_STATUSES, ctx)


if __name__ == '__main__':
    sys.exit(main())
