# -*- coding: utf-8 -*-
"""因子分解机推荐（lightfm，Apache-2.0，薄封装）

输入 CSV：user_col + item_col + 可选 rating_col；可选 --item_features 提供物品侧特征。
训练产物保存嵌入矩阵与映射（不依赖反序列化 LightFM 内部对象），预测用学到的
user/item 隐向量内积加偏置打分（与 LightFM.predict 的线性部分一致）。
"""
from metrics import regression_metrics
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'user_mapping', 'item_mapping', 'user_embeddings',
                'item_embeddings', 'user_biases', 'item_biases'):
        if key not in bundle:
            raise ValueError('模型文件不是 fm 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _score(bundle, users, items):
    """按映射取隐向量与偏置计算分数；未知 id 显式报错"""
    import numpy as np
    users = [str(u) for u in users]
    items = [str(i) for i in items]
    user_mapping, item_mapping = bundle['user_mapping'], bundle['item_mapping']
    missing_users = sorted({u for u in users if u not in user_mapping})
    missing_items = sorted({i for i in items if i not in item_mapping})
    if missing_users:
        raise ValueError('数据含训练未见过的 user: %s' % ','.join(missing_users[:10]))
    if missing_items:
        raise ValueError('数据含训练未见过的 item: %s' % ','.join(missing_items[:10]))
    user_idx = np.array([user_mapping[u] for u in users], dtype=int)
    item_idx = np.array([item_mapping[i] for i in items], dtype=int)
    scores = (np.sum(bundle['user_embeddings'][user_idx] * bundle['item_embeddings'][item_idx], axis=1)
              + bundle['user_biases'][user_idx] + bundle['item_biases'][item_idx])
    return scores


def _read_pairs(df, user_col, item_col, rating_col):
    for col in (user_col, item_col):
        if col not in df.columns:
            raise ValueError('列不存在: %s（可用列: %s）' % (col, ','.join(map(str, df.columns))))
    users = df[user_col].astype(str).tolist()
    items = df[item_col].astype(str).tolist()
    if rating_col:
        if rating_col not in df.columns:
            raise ValueError('评分列不存在: %s（隐式反馈请将 --rating_col 留空）' % rating_col)
        ratings = df[rating_col].astype(float).tolist()
    else:
        ratings = [1.0] * len(users)
    return users, items, ratings


def train(args):
    from lightfm import LightFM
    from lightfm.data import Dataset
    import joblib
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    users, items, ratings = _read_pairs(df, args.user_col, args.item_col, args.rating_col)

    item_feature_rows = None
    feature_cols = []
    if args.item_features:
        import pandas as pd
        fdf = read_table(args.item_features)
        if args.item_col not in fdf.columns:
            raise ValueError('item 特征数据缺少列: %s' % args.item_col)
        feature_cols = [c for c in resolve_columns(fdf, args.features) if c != args.item_col]
        if not feature_cols:
            raise ValueError('item 特征数据没有可用的特征列')
        if fdf[args.item_col].isna().any():
            raise ValueError('item 特征数据含空 item 值')
        item_feature_rows = fdf
        item_tokens = sorted({'%s=%s' % (c, v) for c in feature_cols for v in fdf[c].astype(str).unique()})
        all_items = set(items) | set(fdf[args.item_col].astype(str).tolist())
    else:
        item_tokens = None
        all_items = set(items)

    if any(r != r for r in ratings):
        raise ValueError('评分列含缺失值（NaN）')
    dataset = Dataset()
    dataset.fit(users=set(users), items=all_items,
                item_features=item_tokens if item_tokens else None)
    interactions, _weights = dataset.build_interactions(
        list(zip(users, items, ratings)))
    item_feature_matrix = None
    if item_feature_rows is not None:
        rows = (
            (str(row[args.item_col]), ['%s=%s' % (c, row[c]) for c in feature_cols])
            for _, row in item_feature_rows.iterrows()
        )
        item_feature_matrix = dataset.build_item_features(rows)

    model = LightFM(loss=args.loss, no_components=args.no_components,
                    learning_rate=args.learning_rate, user_alpha=args.user_alpha,
                    item_alpha=args.item_alpha, random_state=args.random_state)
    model.fit(interactions, item_features=item_feature_matrix,
              epochs=args.epochs, verbose=False)

    user_mapping, _user_feature_mapping, item_mapping, _item_feature_mapping = dataset.mapping()
    bundle = {
        'algorithm': 'fm',
        'user_mapping': {str(k): int(v) for k, v in user_mapping.items()},
        'item_mapping': {str(k): int(v) for k, v in item_mapping.items()},
        'user_embeddings': model.user_embeddings.copy(),
        'item_embeddings': model.item_embeddings.copy(),
        'user_biases': model.user_biases.copy(),
        'item_biases': model.item_biases.copy(),
        'user_col': args.user_col, 'item_col': args.item_col, 'rating_col': args.rating_col,
        'loss': args.loss,
    }
    scores = _score(bundle, users, items)
    metrics = regression_metrics(ratings, scores)
    metrics['n_interactions'] = len(users)
    bundle['metrics'] = metrics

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
    user_col = bundle.get('user_col', args.user_col)
    item_col = bundle.get('item_col', args.item_col)
    for col in (user_col, item_col):
        if col not in df.columns:
            raise ValueError('数据缺少列: %s（可用列: %s）' % (col, ','.join(map(str, df.columns))))
    scores = _score(bundle, df[user_col].astype(str).tolist(), df[item_col].astype(str).tolist())
    result = df.copy()
    result['prediction'] = scores.tolist()
    write_table(result, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    user_col = bundle.get('user_col', args.user_col)
    item_col = bundle.get('item_col', args.item_col)
    rating_col = bundle.get('rating_col', args.rating_col)
    if not rating_col or rating_col not in df.columns:
        raise ValueError('evaluate 需要测试数据包含评分列（--rating_col），当前: %s' % rating_col)
    users, items, ratings = _read_pairs(df, user_col, item_col, rating_col)
    scores = _score(bundle, users, items)
    metrics = regression_metrics(ratings, scores)
    metrics['n_interactions'] = len(users)
    write_json(metrics, args.metrics_path)
    return metrics
