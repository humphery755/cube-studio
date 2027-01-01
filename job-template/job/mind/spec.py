"""MIND 多兴趣动态路由召回 算子规格：模型注册信息与 CLI 参数到 torch-rechub 构造参数的纯函数映射。

上游开源库：torch-rechub==1.1.0（Datawhale，MIT License）
上游模型：torch_rechub.models.matching.MIND
论文：Multi-Interest Network with Dynamic Routing for Recommendation (arXiv:1904.08030)
"""
import os
import sys

_JOB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _JOB_ROOT not in sys.path:
    sys.path.insert(0, _JOB_ROOT)

MODEL_NAME = 'mind'
FAMILY = 'matching'
UPSTREAM_LIBRARY = 'torch-rechub==1.1.0'
UPSTREAM_LICENSE = 'MIT'
UPSTREAM_MODEL = 'torch_rechub.models.matching.MIND'
SUPPORTED_MODES = ('train', 'evaluate', 'predict')

def build_model_params(args):
    return {
        'temperature': args.temperature,
        'interest_num': args.interest_num,
        'max_length': args.seq_max_len,
        'dynamic_interest': bool(args.dynamic_interest),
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
    if args.match_mode != 'listwise':
        raise ValueError('MIND 仅支持 --match_mode listwise，当前: %s' % args.match_mode)
    if args.in_batch_neg:
        raise ValueError('MIND 多兴趣塔不支持 --in_batch_neg（批内形状与多兴趣维度不兼容）')
    if args.temperature <= 0:
        raise ValueError('--temperature 必须大于 0')
    build_model_params(args)

