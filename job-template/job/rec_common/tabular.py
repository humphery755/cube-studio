"""表格类推荐数据的特征预处理（排序 CTR / 多任务 MTL 共用）。

所有预处理参数（类别映射、归一化 min/scale）写入 schema.json，
评估/预测模式按 schema 复现训练时编码，不依赖外部 pickle。
"""
import numpy as np
import pandas as pd

from rec_common.args_utils import parse_history, parse_str_list

MISSING_TOKEN = '__missing__'


def resolve_feature_cols(df, exclude_cols, sparse_raw, dense_raw):
    """解析并校验稀疏/稠密特征列。

    规则：
    - 显式给出 --sparse_cols 与 --dense_cols 时严格按给定列；
    - 都未给出时按 dtype 自动推断（非数值为稀疏，数值为稠密）；
    - 只给出其中一类时，另一类取排除标签及已指定列之外的剩余列。
    """
    excluded = set(exclude_cols)
    explicit_sparse = parse_str_list(sparse_raw)
    explicit_dense = parse_str_list(dense_raw)
    for name in explicit_sparse + explicit_dense:
        if name not in df.columns:
            raise ValueError('特征列不存在于数据集: %s' % name)
    overlap = set(explicit_sparse) & set(explicit_dense)
    if overlap:
        raise ValueError('--sparse_cols 与 --dense_cols 存在重复列: %s' % ','.join(sorted(overlap)))
    bad = (set(explicit_sparse) | set(explicit_dense)) & excluded
    if bad:
        raise ValueError('标签/序列列不能同时作为普通特征: %s' % ','.join(sorted(bad)))

    if not explicit_sparse and not explicit_dense:
        sparse_cols, dense_cols = [], []
        for col in df.columns:
            if col in excluded:
                continue
            if pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col]):
                dense_cols.append(col)
            else:
                sparse_cols.append(col)
        return sparse_cols, dense_cols

    if explicit_sparse:
        remaining = [c for c in df.columns if c not in excluded and c not in set(explicit_sparse) and c not in set(explicit_dense)]
        return explicit_sparse, explicit_dense or remaining
    remaining = [c for c in df.columns if c not in excluded and c not in set(explicit_dense) and c not in set(explicit_sparse)]
    return remaining, explicit_dense


def fit_tabular_schema(df, sparse_cols, dense_cols):
    """在训练数据上拟合特征编码 schema。"""
    sparse_schema = {}
    for col in sparse_cols:
        series = df[col].where(df[col].notna(), MISSING_TOKEN).astype(str)
        classes = sorted(series.unique().tolist())
        sparse_schema[col] = {'classes': classes, 'vocab_size': len(classes) + 1}
    dense_schema = {}
    for col in dense_cols:
        values = pd.to_numeric(df[col]).astype(float).fillna(0.0).to_numpy()
        vmin, vmax = float(values.min()), float(values.max())
        scale = 1.0 / (vmax - vmin) if vmax > vmin else 1.0
        dense_schema[col] = {'min': vmin, 'scale': scale}
    return {
        'sparse_order': list(sparse_cols),
        'dense_order': list(dense_cols),
        'sparse': sparse_schema,
        'dense': dense_schema,
    }


def _encode_sparse(series, classes):
    mapping = {value: index + 1 for index, value in enumerate(classes)}
    text = series.where(series.notna(), MISSING_TOKEN).astype(str)
    return text.map(lambda token: mapping.get(token, 0)).to_numpy(dtype=np.int64)


def transform_tabular(df, schema):
    """按训练 schema 编码特征，返回可直接喂给 torch-rechub 的 x 字典。"""
    x = {}
    for col in schema['sparse_order']:
        x[col] = _encode_sparse(df[col], schema['sparse'][col]['classes'])
    for col in schema['dense_order']:
        raw = pd.to_numeric(df[col]).astype(float).fillna(0.0).to_numpy()
        spec = schema['dense'][col]
        x[col] = ((raw - spec['min']) * spec['scale']).astype(np.float32)
    return x


def fit_sequence_schema(df, target_col, history_col, seq_max_len):
    """为目标 id 与历史序列构建共享词表（1..K，0 为 padding）。"""
    tokens = set()
    for value in df[target_col].where(df[target_col].notna(), MISSING_TOKEN).astype(str):
        tokens.add(value)
    for raw in df[history_col]:
        for value in parse_history(raw):
            tokens.add(str(value))
    classes = sorted(tokens)
    return {'classes': classes, 'vocab_size': len(classes) + 1, 'seq_max_len': int(seq_max_len)}


def transform_sequence(df, seq_schema, target_col, history_col):
    """按序列词表编码目标列与历史序列（2D padding 到 seq_max_len）。"""
    mapping = {token: index + 1 for index, token in enumerate(seq_schema['classes'])}
    max_len = seq_schema['seq_max_len']
    targets = df[target_col].where(df[target_col].notna(), MISSING_TOKEN).astype(str)
    target_arr = targets.map(lambda token: mapping.get(token, 0)).to_numpy(dtype=np.int64)
    padded = np.zeros((len(df), max_len), dtype=np.int64)
    for row_index, raw in enumerate(df[history_col]):
        encoded = [mapping.get(str(value), 0) for value in parse_history(raw)]
        encoded = encoded[-max_len:] if len(encoded) > max_len else encoded
        padded[row_index, :len(encoded)] = encoded
    return target_arr, padded


def build_ctr_features(schema, embed_dim):
    """构造排序模型的 SparseFeature/DenseFeature 列表（顺序与 schema 一致）。"""
    from torch_rechub.basic.features import DenseFeature, SparseFeature

    sparse_features = []
    for col in schema['sparse_order']:
        vocab_size = schema['sparse'][col]['vocab_size']
        sparse_features.append(SparseFeature(col, vocab_size=vocab_size, embed_dim=embed_dim))
    dense_features = [DenseFeature(col) for col in schema['dense_order']]
    return sparse_features, dense_features
