# -*- coding: utf-8 -*-
"""SVD 降维（scikit-learn TruncatedSVD，BSD-3，薄封装）

输入为数值特征列矩阵，拟合 TruncatedSVD 后输出主成分得分（列 svd_0..svd_k-1）。
指标包含解释方差比之和与相对重构误差 ||X - X_rec||_F / ||X||_F。
"""
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _feature_columns(df, features):
    if features and str(features).strip():
        columns = resolve_columns(df, features)
        bad = [c for c in columns if df[c].dtype.kind not in 'iuf']
        if bad:
            raise ValueError('SVD 需要数值特征列，以下列非数值: %s' % ','.join(map(str, bad)))
    else:
        columns = resolve_columns(df, None, numeric_only=True)
    if not columns:
        raise ValueError('没有可用的数值特征列')
    return columns


def _matrix(df, columns):
    import numpy as np
    data = df[columns].to_numpy(dtype=float)
    if data.size == 0:
        raise ValueError('输入数据为空')
    if not np.all(np.isfinite(data)):
        raise ValueError('输入数据含缺失或非有限值，请先填充缺失值')
    return data


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'features', 'model'):
        if key not in bundle:
            raise ValueError('模型文件不是 svd 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _transform_frame(bundle, df):
    import numpy as np
    import pandas as pd
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    data = _matrix(df, bundle['features'])
    transformed = bundle['model'].transform(data)
    columns = ['svd_%d' % i for i in range(transformed.shape[1])]
    return transformed, pd.DataFrame(transformed, columns=columns)


def _relative_error(bundle, data):
    import numpy as np
    transformed = bundle['model'].transform(data)
    reconstructed = bundle['model'].inverse_transform(transformed)
    denominator = float(np.linalg.norm(data))
    if denominator == 0:
        return 0.0
    return float(np.linalg.norm(data - reconstructed) / denominator)


def train(args):
    import joblib
    from sklearn.decomposition import TruncatedSVD
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    columns = _feature_columns(df, args.features)
    data = _matrix(df, columns)
    if args.n_components < 1 or args.n_components >= data.shape[1]:
        raise ValueError('--n_components 必须满足 1 <= k < 特征数(%d)，当前: %d' % (
            data.shape[1], args.n_components))
    model = TruncatedSVD(n_components=args.n_components, random_state=args.random_state)
    transformed = model.fit_transform(data)
    metrics = {
        'n_components': int(args.n_components),
        'explained_variance_ratio_sum': float(model.explained_variance_ratio_.sum()),
        'reconstruction_error': _relative_error({'model': model}, data),
        'n_samples': int(data.shape[0]),
    }
    bundle = {'algorithm': 'svd', 'features': columns, 'model': model, 'metrics': metrics}
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.output:
        import pandas as pd
        score_columns = ['svd_%d' % i for i in range(transformed.shape[1])]
        write_table(pd.DataFrame(transformed, columns=score_columns), args.output)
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
    _transformed, frame = _transform_frame(bundle, df)
    write_table(frame, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    _transformed, frame = _transform_frame(bundle, df)
    metrics = {
        'n_samples': int(len(df)),
        'n_components': int(frame.shape[1]),
        'reconstruction_error': _relative_error(bundle, _matrix(df, bundle['features'])),
    }
    write_json(metrics, args.metrics_path)
    return metrics
