# -*- coding: utf-8 -*-
"""Megatron-LM 分布式训练 launcher：提交 Kubeflow MPIJob，mpirun 拉起 Megatron-LM。"""
import argparse
import os
import sys

_BASE_DIR = os.path.dirname(os.path.realpath(__file__))
for _path in (_BASE_DIR, os.path.abspath(os.path.join(_BASE_DIR, '..', '..'))):
    if _path not in sys.path:
        sys.path.append(_path)

from job.pkgs.distributed_launcher import (
    KUBEFLOW_SUCCESS_STATUSES,
    MPI_CRD_INFO,
    build_mpijob,
    launch_job,
    load_context,
    make_job_name,
    resolve_volumes,
)

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/megatron-lm:20270101'
JOB_PREFIX = 'megatron-lm'


def build_job(args, ctx, name):
    image = args.work_images or DEFAULT_IMAGE
    return build_mpijob(
        name=name,
        ctx=ctx,
        num_workers=int(args.num_worker),
        launcher_image=image,
        worker_image=image,
        working_dir=args.working_dir,
        command=args.command,
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser('megatron-lm launcher')
    parser.add_argument('--work_images', type=str, default=DEFAULT_IMAGE,
                        help='Launcher/Worker 运行镜像（需包含 mpirun 与 Megatron-LM），默认使用本算子镜像')
    parser.add_argument('--working_dir', type=str, default='/mnt/', required=True,
                        help='训练命令的启动目录')
    parser.add_argument('--command', type=str, default='python3 pretrain_gpt.py', required=True,
                        help='mpirun 拉起的 Megatron-LM 训练命令')
    parser.add_argument('--num_worker', type=int, default=2,
                        help='Worker 副本数（mpirun -np 的进程总数）')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    print('%s args: %s' % (__file__, args), flush=True)
    ctx = load_context()
    resolve_volumes(ctx)
    name = make_job_name(JOB_PREFIX, ctx.get('pipeline_name', ''))
    body = build_job(args, ctx, name)
    return launch_job(MPI_CRD_INFO, name, body, KUBEFLOW_SUCCESS_STATUSES, ctx)


if __name__ == '__main__':
    sys.exit(main())
