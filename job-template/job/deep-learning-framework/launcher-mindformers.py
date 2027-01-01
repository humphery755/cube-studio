# -*- coding: utf-8 -*-
"""MindFormers 分布式训练 launcher：提交 Kubeflow PyTorchJob（Master/Worker）。

MindFormers 基于 MindSpore，但平台沿用 Kubeflow PyTorchJob 作为 Master/Worker
的调度载体（作业名前缀 mindjob-）；worker 命令末尾追加
<WORKER_NUM> <LOCAL_WORKER> $MASTER_ADDR $MASTER_PORT $RANK 供 MindFormers 组网。
"""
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

DEFAULT_IMAGE = 'ccr.ccs.tencentyun.com/cube-studio/deep-learning-framework:20270101'
JOB_PREFIX = 'mindjob'


def build_mindformers_command(command, num_workers):
    """在用户命令后追加 MindFormers 组网所需的 5 个位置参数。"""
    return ('%s %d "$(hostname -s | awk -F- \'{print $NF}\')" '
            '"${MASTER_ADDR}" "${MASTER_PORT:-23456}" "${RANK:-0}"'
            % (command, int(num_workers)))


def build_job(args, ctx, name):
    return build_pytorch_job(
        name=name,
        ctx=ctx,
        num_workers=int(args.num_worker),
        image=args.image or DEFAULT_IMAGE,
        working_dir=args.working_dir,
        command=args.command,
        append_worker_args=build_mindformers_command,
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser('mindformers launcher')
    parser.add_argument('--image', type=str, default=DEFAULT_IMAGE,
                        help='worker 运行镜像，默认使用本算子内置 MindSpore/MindFormers 的镜像')
    parser.add_argument('--working_dir', type=str, default='/mnt/', required=True,
                        help='训练命令的启动目录')
    parser.add_argument('--command', type=str, default='python3 mnist.py', required=True,
                        help='训练启动命令，launcher 会追加 worker 数/本机序号/master 地址端口/rank')
    parser.add_argument('--num_worker', type=int, default=3,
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
