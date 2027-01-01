"""ESMM 全空间多任务模型 算子规格：模型注册信息与 CLI 参数到 torch-rechub 构造参数的纯函数映射。

上游开源库：torch-rechub==1.1.0（Datawhale，MIT License）
上游模型：torch_rechub.models.multi_task.ESMM
论文：Entire Space Multi-Task Model: An Effective Approach for Estimating Post-Click Conversion Rate (SIGIR 2018)
"""
import os
import sys

_JOB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _JOB_ROOT not in sys.path:
    sys.path.insert(0, _JOB_ROOT)

MODEL_NAME = 'esmm'
FAMILY = 'multi_task'
UPSTREAM_LIBRARY = 'torch-rechub==1.1.0'
UPSTREAM_LICENSE = 'MIT'
UPSTREAM_MODEL = 'torch_rechub.models.multi_task.ESMM'
SUPPORTED_MODES = ('train', 'evaluate', 'predict')

def build_model_params(args):
    from rec_common.args_utils import parse_int_list as _int_list, parse_str_list
    label_cols = parse_str_list(args.label_cols)
    if len(label_cols) != 3:
        raise ValueError('ESMM 需要 3 个标签列（依次为 cvr/ctr/ctcvr），当前: %s' % len(label_cols))
    tower = {
        'dims': _int_list(args.tower_dims, '--tower_dims'),
        'dropout': args.dropout,
        'activation': args.activation,
    }
    return {'cvr_params': dict(tower), 'ctr_params': dict(tower)}


def validate_args(args):
    if args.mode not in SUPPORTED_MODES:
        raise ValueError('不支持的 --mode: %s（支持 %s）' % (args.mode, '/'.join(SUPPORTED_MODES)))
    if args.model_name != MODEL_NAME:
        raise ValueError('本算子仅支持 --model_name %s，当前: %s' % (MODEL_NAME, args.model_name))
    if not args.dataset_path:
        raise ValueError('必须提供 --dataset_path')
    if not args.output_dir:
        raise ValueError('必须提供 --output_dir')
    from rec_common.args_utils import parse_str_list
    task_types = parse_str_list(args.task_types)
    if task_types and len(task_types) != 3:
        raise ValueError('ESMM 的 --task_types 数量必须为 3')
    for task_type in task_types:
        if task_type not in ('classification', 'regression'):
            raise ValueError('--task_types 仅支持 classification/regression，当前: %s' % task_type)
    build_model_params(args)

