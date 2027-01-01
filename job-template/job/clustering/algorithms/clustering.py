# -*- coding: utf-8 -*-
"""聚类（scikit-learn KMeans/DBSCAN/AgglomerativeClustering，BSD-3，薄封装）

模型 bundle：{algorithm, features, model, metrics}。
kmeans 支持对新样本 predict；dbscan 与 agglomerative 无 predict，仅支持 train/evaluate
（predict 模式显式报错，不静默降级）。
"""
from metrics import clustering_metrics
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _feature_columns(df, features):
    if features and str(features).strip():
        columns = resolve_columns(df, features)
        bad = [c for c in columns if df[c].dtype.kind not in 'iuf']
        if bad:
            raise ValueError('聚类需要数值特征列，以下列非数值: %s' % ','.join(map(str, bad)))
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


def _make_model(args):
    from sklearn.cluster import AgglomerativeClustering, DBSCAN, KMeans
    if args.algorithm == 'kmeans':
        if args.n_clusters < 1:
            raise ValueError('--n_clusters 必须为正整数')
        return KMeans(n_clusters=args.n_clusters, random_state=args.random_state, n_init=10)
    if args.algorithm == 'dbscan':
        if args.eps <= 0:
            raise ValueError('--eps 必须为正数')
        if args.min_samples < 1:
            raise ValueError('--min_samples 必须为正整数')
        return DBSCAN(eps=args.eps, min_samples=args.min_samples)
    if args.algorithm == 'agglomerative':
        if args.n_clusters < 1:
            raise ValueError('--n_clusters 必须为正整数')
        if args.linkage not in ('ward', 'complete', 'average', 'single'):
            raise ValueError('不支持的 --linkage: %s（ward/complete/average/single）' % args.linkage)
        return AgglomerativeClustering(n_clusters=args.n_clusters, linkage=args.linkage)
    raise ValueError('未知算法: %s（已注册: kmeans/dbscan/agglomerative）' % args.algorithm)


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'features', 'model'):
        if key not in bundle:
            raise ValueError('模型文件不是 clustering 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def train(args):
    import joblib
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    columns = _feature_columns(df, args.features)
    data = _matrix(df, columns)
    if args.algorithm in ('kmeans', 'agglomerative') and args.n_clusters > len(data):
        raise ValueError('--n_clusters(%d) 不能大于样本数(%d)' % (args.n_clusters, len(data)))
    model = _make_model(args)
    labels = model.fit_predict(data)
    metrics = clustering_metrics(data, labels, model=model)
    bundle = {'algorithm': args.algorithm, 'features': columns, 'model': model, 'metrics': metrics}
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.output:
        result = df.copy()
        result['cluster'] = [int(v) for v in labels]
        write_table(result, args.output)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return bundle


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = _load_bundle(args.model_path)
    model = bundle['model']
    if not hasattr(model, 'predict'):
        raise ValueError('算法 %s 不支持 predict 模式（仅 kmeans 支持对新样本分配簇）' % bundle['algorithm'])
    df = read_table(args.test_data)
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    data = _matrix(df, bundle['features'])
    labels = model.predict(data)
    result = df.copy()
    result['cluster'] = [int(v) for v in labels]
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
    data = _matrix(df, bundle['features'])
    model = bundle['model']
    if hasattr(model, 'predict'):
        labels = model.predict(data)
        metrics = clustering_metrics(data, labels, model=model)
    else:
        from sklearn.base import clone
        fresh = clone(model)
        labels = fresh.fit_predict(data)
        metrics = clustering_metrics(data, labels, model=fresh)
    metrics['n_samples'] = int(len(data))
    write_json(metrics, args.metrics_path)
    return metrics
