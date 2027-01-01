# -*- coding: utf-8 -*-
"""Hivemind 分布式训练 launcher：提交 Kubeflow PyTorchJob，去中心化 DHT 由 Hivemind 本体维护。"""
import argparse
import os
import sys

_BASE_DIR = os.path.dirname(os.path.realpath(__file__))
for _path in (_BASE_DIR, os.path.abspath(os.path.join(_BASE_DIR, '..', '..'))):
    if _path not in sys.path:
        sys.path.append(_path)

from job.pkgs.distributed_launcher import (
    KUBEFLOW_SUCCESS_STATUSES,
    PYTORCH_CRD_INFO,
    build_pytorch_job,
    launch_job,
    load_context,
    make_job_name,
    resolve_volumes,
)

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/hivemind:20270101'
JOB_PREFIX = 'hivemind'


def build_job(args, ctx, name):
    return build_pytorch_job(
        name=name,
        ctx=ctx,
        num_workers=int(args.num_worker),
        image=args.work_images or DEFAULT_IMAGE,
        working_dir=args.working_dir,
        command=args.command,
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser('hivemind launcher')
    parser.add_argument('--work_images', type=str, default=DEFAULT_IMAGE,
                        help='worker 运行镜像（需包含 PyTorch 与 hivemind），默认使用本算子镜像')
    parser.add_argument('--working_dir', type=str, default='/mnt/', required=True,
                        help='训练命令的启动目录')
    parser.add_argument('--command', type=str, default='python3 train.py', required=True,
                        help='训练启动命令（可用 MASTER_ADDR/RANK/WORLD_SIZE 组装 initial_peers）')
    parser.add_argument('--num_worker', type=int, default=2,
                        help='分布式 worker 总数（Master 计入其中一个 worker）')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    print('%s args: %s' % (__file__, args), flush=True)
    ctx = load_context()
    resolve_volumes(ctx)
    name = make_job_name(JOB_PREFIX, ctx.get('pipeline_name', ''))
    body = build_job(args, ctx, name)
    return launch_job(PYTORCH_CRD_INFO, name, body, KUBEFLOW_SUCCESS_STATUSES, ctx)


if __name__ == '__main__':
    sys.exit(main())
