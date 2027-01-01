# -*- coding: utf-8 -*-
"""Megatron 分布式训练 launcher：提交 Volcano Job，支持 --cluster 声明多角色规格。"""
import argparse
import os
import re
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

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/megatron:20270101'
JOB_PREFIX = 'megatron'


def parse_cluster_spec(cluster):
    """解析 --cluster：每行 角色=数量 或 角色:数量，返回 [(role, replicas), ...]。"""
    tasks = []
    for line in re.split(r'\r|\n', cluster or ''):
        line = line.strip()
        if not line:
            continue
        parts = re.split(r'[=:]', line, maxsplit=1)
        if len(parts) != 2:
            raise ValueError('--cluster 行格式应为 角色=数量 或 角色:数量: %r' % line)
        role = parts[0].strip()
        count_text = parts[1].strip()
        if not role or not count_text.isdigit():
            raise ValueError('--cluster 角色或数量非法: %r' % line)
        count = int(count_text)
        if count < 1:
            raise ValueError('--cluster 角色 %s 数量必须 >= 1' % role)
        tasks.append((role, count))
    if not tasks:
        raise ValueError('--cluster 不能为空')
    return tasks


def build_job(args, ctx, name):
    role_specs = parse_cluster_spec(args.cluster)
    tasks = [{
        'name': role,
        'replicas': count,
        'image': args.image or DEFAULT_IMAGE,
        'working_dir': args.working_dir,
        'command': args.command,
        'env': {'VC_TASK_ROLE': role},
    } for role, count in role_specs]
    return build_volcano_job(
        name=name,
        ctx=ctx,
        tasks=tasks,
        min_available=sum(count for _, count in role_specs),
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser('megatron launcher')
    parser.add_argument('--image', type=str, default=DEFAULT_IMAGE,
                        help='worker 运行镜像，默认使用本算子内置 Megatron-LM 的镜像')
    parser.add_argument('--working_dir', type=str, default='/mnt/', required=True,
                        help='训练命令的启动目录')
    parser.add_argument('--command', type=str, default='python3 mnist.py', required=True,
                        help='训练启动命令（可用 VC_TASK_ROLE/VC_TASK_INDEX 区分角色）')
    parser.add_argument('--cluster', type=str, default='worker=3',
                        help='按行的角色规格，每行 角色=数量 或 角色:数量，如 master=1\\nworker=3')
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
