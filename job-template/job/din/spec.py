"""DIN 深度兴趣网络 算子规格：模型注册信息与 CLI 参数到 torch-rechub 构造参数的纯函数映射。

上游开源库：torch-rechub==1.1.0（Datawhale，MIT License）
上游模型：torch_rechub.models.ranking.DIN
论文：Deep Interest Network for Click-Through Rate Prediction (KDD 2018)
"""
import os
import sys

_JOB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _JOB_ROOT not in sys.path:
    sys.path.insert(0, _JOB_ROOT)

MODEL_NAME = 'din'
FAMILY = 'ranking'
UPSTREAM_LIBRARY = 'torch-rechub==1.1.0'
UPSTREAM_LICENSE = 'MIT'
UPSTREAM_MODEL = 'torch_rechub.models.ranking.DIN'
SUPPORTED_MODES = ('train', 'evaluate', 'predict')

def build_model_params(args):
    from rec_common.args_utils import parse_int_list as _int_list
    return {
        'mlp_params': {
            'dims': _int_list(args.hidden_dims, '--hidden_dims'),
            'dropout': args.dropout,
        },
        'attention_mlp_params': {
            'dims': _int_list(args.attention_dims, '--attention_dims'),
            'activation': args.attention_activation,
            'use_softmax': bool(args.attention_use_softmax),
        },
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
    if args.mode == 'train' and not (0 < args.test_size < 1):
        raise ValueError('--test_size 必须在 (0, 1) 之间，当前: %s' % args.test_size)
    if args.seq_max_len <= 0:
        raise ValueError('--seq_max_len 必须为正整数')
    if args.history_col == args.target_col:
        raise ValueError('--history_col 与 --target_col 不能为同一列')
    build_model_params(args)

