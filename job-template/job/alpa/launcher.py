# -*- coding: utf-8 -*-
"""Alpa 分布式训练 launcher：提交 Volcano Job，Alpa 通过 Ray 集群组织多机多卡。"""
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

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/alpa:20270101'
JOB_PREFIX = 'alpa'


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
    parser = argparse.ArgumentParser('alpa launcher')
    parser.add_argument('--work_images', type=str, default=DEFAULT_IMAGE,
                        help='worker 运行镜像（需包含 JAX/Alpa/Ray），默认使用本算子镜像')
    parser.add_argument('--working_dir', type=str, default='/mnt/', required=True,
                        help='启动目录')
    parser.add_argument('--command', type=str, default='python3 train.py', required=True,
                        help='启动命令（可用 VC_WORKER_HOSTS 首节点作为 Ray head 地址）')
    parser.add_argument('--num_worker', type=int, default=2,
                        help='worker 副本数（Ray 节点/训练节点数）')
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
