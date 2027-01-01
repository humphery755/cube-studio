"""PLE 渐进式分层提取多任务模型 算子规格：模型注册信息与 CLI 参数到 torch-rechub 构造参数的纯函数映射。

上游开源库：torch-rechub==1.1.0（Datawhale，MIT License）
上游模型：torch_rechub.models.multi_task.PLE
论文：Progressive Layered Extraction (PLE): A Novel Multi-Task Learning (MTL) Model for Personalized Recommendations (RecSys 2020)
"""
import os
import sys

_JOB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _JOB_ROOT not in sys.path:
    sys.path.insert(0, _JOB_ROOT)

MODEL_NAME = 'ple'
FAMILY = 'multi_task'
UPSTREAM_LIBRARY = 'torch-rechub==1.1.0'
UPSTREAM_LICENSE = 'MIT'
UPSTREAM_MODEL = 'torch_rechub.models.multi_task.PLE'
SUPPORTED_MODES = ('train', 'evaluate', 'predict')

def build_model_params(args):
    from rec_common.args_utils import parse_int_list as _int_list, parse_str_list
    label_cols = parse_str_list(args.label_cols)
    if not label_cols:
        raise ValueError('必须提供 --label_cols')
    expert_params = {
        'dims': _int_list(args.hidden_dims, '--hidden_dims'),
        'dropout': args.dropout,
        'activation': args.activation,
    }
    tower = {
        'dims': _int_list(args.tower_dims, '--tower_dims'),
        'dropout': args.dropout,
        'activation': args.activation,
    }
    return {
        'n_level': args.n_level,
        'n_expert_specific': args.n_expert_specific,
        'n_expert_shared': args.n_expert_shared,
        'expert_params': expert_params,
        'tower_params_list': [dict(tower) for _ in range(len(label_cols))],
    }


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
    n_task = len(parse_str_list(args.label_cols))
    if n_task < 1:
        raise ValueError('必须提供 --label_cols')
    if task_types and len(task_types) != n_task:
        raise ValueError('--task_types 数量必须与 --label_cols 数量一致')
    for task_type in task_types:
        if task_type not in ('classification', 'regression'):
            raise ValueError('--task_types 仅支持 classification/regression，当前: %s' % task_type)
    if args.n_level < 1 or args.n_expert_specific < 1 or args.n_expert_shared < 0:
        raise ValueError('--n_level/--n_expert_specific 必须为正，--n_expert_shared 不能为负')
    build_model_params(args)

