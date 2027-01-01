# -*- coding: utf-8 -*-
"""隐马尔可夫模型（hmmlearn，BSD-3，薄封装）

观测数据 CSV 为数值列；--group_col 指定序列分组列（留空整表算一条序列）。
模型 bundle：{algorithm, features, group_col, model, metrics}。
"""
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _feature_columns(df, features):
    if features and str(features).strip():
        columns = resolve_columns(df, features)
        bad = [c for c in columns
               if not (df[c].dtype.kind in 'iuf')]
        if bad:
            raise ValueError('HMM 需要数值特征列，以下列非数值: %s' % ','.join(map(str, bad)))
    else:
        columns = resolve_columns(df, None, numeric_only=True)
    if not columns:
        raise ValueError('没有可用的数值特征列')
    return columns


def _sequence_layout(df, group_col):
    """按分组首次出现顺序排列行，返回 (有序行位置列表, 各序列长度或 None)"""
    if not group_col:
        return list(range(len(df))), None
    if group_col not in df.columns:
        raise ValueError('分组列不存在: %s（可用列: %s）' % (
            group_col, ','.join(map(str, df.columns))))
    positions = {}
    order = []
    for pos, value in enumerate(df[group_col].tolist()):
        if value not in positions:
            positions[value] = []
            order.append(value)
        positions[value].append(pos)
    ordered = [p for key in order for p in positions[key]]
    lengths = [len(positions[key]) for key in order]
    return ordered, lengths


def _prepare_matrix(df, columns, group_col, algorithm):
    import numpy as np
    ordered, lengths = _sequence_layout(df, group_col)
    if not ordered:
        raise ValueError('输入数据为空')
    data = df.iloc[ordered][columns].to_numpy(dtype=float)
    if not np.all(np.isfinite(data)):
        raise ValueError('观测数据含缺失或非有限值，请先清洗')
    if algorithm == 'multinomial':
        if (data < 0).any():
            raise ValueError('multinomial 需要非负整数观测，当前含负值')
        if not np.allclose(data, np.round(data)):
            raise ValueError('multinomial 需要整数观测')
    return data, lengths, ordered


def _make_model(args):
    from hmmlearn import hmm
    if args.algorithm == 'gaussian':
        return hmm.GaussianHMM(n_components=args.n_components,
                               covariance_type=args.covariance_type,
                               n_iter=args.n_iter, tol=args.tol, random_state=args.random_state)
    if args.algorithm == 'gaussian_mixture':
        return hmm.GMMHMM(n_components=args.n_components, n_mix=args.n_mix,
                          covariance_type=args.covariance_type,
                          n_iter=args.n_iter, tol=args.tol, random_state=args.random_state)
    if args.algorithm == 'multinomial':
        return hmm.MultinomialHMM(n_components=args.n_components,
                                  n_iter=args.n_iter, tol=args.tol,
                                  random_state=args.random_state)
    raise ValueError('未知算法: %s（已注册: gaussian/gaussian_mixture/multinomial）' % args.algorithm)


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'features', 'group_col', 'model'):
        if key not in bundle:
            raise ValueError('模型文件不是 hmm 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def train(args):
    import joblib
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    if args.n_components < 1:
        raise ValueError('--n_components 必须为正整数')
    df = read_table(args.train_data)
    columns = _feature_columns(df, args.features)
    data, lengths, _ordered = _prepare_matrix(df, columns, args.group_col, args.algorithm)
    model = _make_model(args)
    if lengths is None:
        model.fit(data)
        log_likelihood = float(model.score(data))
    else:
        model.fit(data, lengths)
        log_likelihood = float(model.score(data, lengths))
    metrics = {'log_likelihood': log_likelihood,
               'per_sample_log_likelihood': log_likelihood / len(data),
               'n_samples': int(len(data)), 'n_components': int(args.n_components)}
    bundle = {'algorithm': args.algorithm, 'features': columns, 'group_col': args.group_col,
              'model': model, 'metrics': metrics}
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return bundle


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    data, lengths, ordered = _prepare_matrix(df, bundle['features'], bundle['group_col'], bundle['algorithm'])
    states = bundle['model'].predict(data) if lengths is None else bundle['model'].predict(data, lengths)
    aligned = [None] * len(df)
    for ordered_pos, original_pos in enumerate(ordered):
        aligned[original_pos] = int(states[ordered_pos])
    result = df.copy()
    result['state'] = aligned
    write_table(result, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    data, lengths, _ordered = _prepare_matrix(df, bundle['features'], bundle['group_col'], bundle['algorithm'])
    if lengths is None:
        log_likelihood = float(bundle['model'].score(data))
    else:
        log_likelihood = float(bundle['model'].score(data, lengths))
    metrics = {'log_likelihood': log_likelihood,
               'per_sample_log_likelihood': log_likelihood / len(data),
               'n_samples': int(len(data))}
    write_json(metrics, args.metrics_path)
    return metrics
