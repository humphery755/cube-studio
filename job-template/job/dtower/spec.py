"""DTower 双塔召回模型（上游 DSSM 实现） 算子规格：模型注册信息与 CLI 参数到 torch-rechub 构造参数的纯函数映射。

上游开源库：torch-rechub==1.1.0（Datawhale，MIT License）
上游模型：torch_rechub.models.matching.DSSM
论文：Learning Deep Structured Semantic Models for Web Search using Clickthrough Data (CIKM 2013)
"""
import os
import sys

_JOB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _JOB_ROOT not in sys.path:
    sys.path.insert(0, _JOB_ROOT)

MODEL_NAME = 'dtower'
FAMILY = 'matching'
UPSTREAM_LIBRARY = 'torch-rechub==1.1.0'
UPSTREAM_LICENSE = 'MIT'
UPSTREAM_MODEL = 'torch_rechub.models.matching.DSSM'
SUPPORTED_MODES = ('train', 'evaluate', 'predict')

def _output_dims(args):
    from rec_common.args_utils import parse_int_list as _int_list
    dims = _int_list(args.hidden_dims, '--hidden_dims')
    if dims[-1] != args.embedding_dim:
        dims = dims + [args.embedding_dim]
    return dims


def build_model_params(args):
    tower_params = {
        'dims': _output_dims(args),
        'dropout': args.dropout,
        'activation': args.activation,
    }
    return {
        'temperature': args.temperature,
        'user_params': dict(tower_params),
        'item_params': dict(tower_params),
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
    if args.match_mode != 'pointwise':
        raise ValueError('双塔(DSSM)仅支持 --match_mode pointwise，当前: %s' % args.match_mode)
    if args.in_batch_neg and args.batch_size < 2:
        raise ValueError('--in_batch_neg 需要 --batch_size >= 2')
    if not args.without_history and not args.history_col:
        raise ValueError('未设置 --without_history 时必须提供 --history_col')
    if args.temperature <= 0:
        raise ValueError('--temperature 必须大于 0')
    build_model_params(args)

