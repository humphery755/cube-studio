# -*- coding: utf-8 -*-
"""ParallelFormers 分布式推理/训练 launcher：提交 Volcano Job 多副本执行。"""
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

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/parallel-formers:20270101'
JOB_PREFIX = 'parallelformers'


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
    parser = argparse.ArgumentParser('parallel-formers launcher')
    parser.add_argument('--work_images', type=str, default=DEFAULT_IMAGE,
                        help='worker 运行镜像（需包含 transformers 与 ParallelFormers），默认使用本算子镜像')
    parser.add_argument('--working_dir', type=str, default='/mnt/', required=True,
                        help='启动目录')
    parser.add_argument('--command', type=str, default='python3 inference.py', required=True,
                        help='启动命令（ParallelFormers 的 parallelformers.wrap 在脚本内调用）')
    parser.add_argument('--num_worker', type=int, default=2,
                        help='worker 副本数（可按 VC_TASK_INDEX 分片推理）')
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
