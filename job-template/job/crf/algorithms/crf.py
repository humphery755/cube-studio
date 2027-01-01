# -*- coding: utf-8 -*-
"""CRF 序列标注（sklearn-crfsuite，MIT，薄封装）

输入 CSV：分组列（默认 sequence_id）+ 观测特征列 + 标签列；同组行构成一个序列。
模型 bundle：{algorithm, features, label, group_col, model, metrics}。
"""
from metrics import classification_metrics
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _feature_columns(df, label, features, group_col):
    if label not in df.columns:
        raise ValueError('标签列不存在: %s' % label)
    if features and str(features).strip():
        columns = [c for c in resolve_columns(df, features) if c != label]
        if group_col in columns:
            raise ValueError('特征列不应包含分组列 %s' % group_col)
    else:
        columns = [c for c in df.columns if c not in (label, group_col)]
    if not columns:
        raise ValueError('没有可用的特征列')
    return columns


def _sequence_layout(df, group_col):
    """按分组首次出现顺序切序列，返回 [(分组值, 原行位置列表)]"""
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
    return [(value, positions[value]) for value in order]


def _build_sequences(df, features, group_col, label=None):
    layout = _sequence_layout(df, group_col)
    X = []
    y = []
    for _key, positions in layout:
        seq_x = []
        seq_y = []
        for pos in positions:
            row = df.iloc[pos]
            seq_x.append({col: str(row[col]) for col in features})
            if label is not None:
                seq_y.append(str(row[label]))
        X.append(seq_x)
        if label is not None:
            y.append(seq_y)
    if label is not None:
        return layout, X, y
    return layout, X


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'features', 'label', 'group_col', 'model'):
        if key not in bundle:
            raise ValueError('模型文件不是 crf 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def train(args):
    from sklearn_crfsuite import CRF
    import joblib
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.label:
        raise ValueError('train 模式必须提供 --label')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    features = _feature_columns(df, args.label, args.features, args.group_col)
    _layout, X, y = _build_sequences(df, features, args.group_col, label=args.label)
    model = CRF(algorithm=args.trainer, c1=args.c1, c2=args.c2,
                max_iterations=args.max_iterations,
                all_possible_transitions=bool(args.all_possible_transitions))
    model.fit(X, y)
    predicted = [list(seq) for seq in model.predict(X)]
    y_true_flat = [label for seq in y for label in seq]
    y_pred_flat = [label for seq in predicted for label in seq]
    metrics = classification_metrics(y_true_flat, y_pred_flat)
    bundle = {
        'algorithm': 'crf', 'features': features, 'label': args.label,
        'group_col': args.group_col, 'model': model, 'metrics': metrics,
    }
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return bundle


def _predict_frame(bundle, df):
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    layout, X = _build_sequences(df, bundle['features'], bundle['group_col'])
    predicted = bundle['model'].predict(X)
    predictions = [None] * len(df)
    for (_key, positions), seq_pred in zip(layout, predicted):
        if len(seq_pred) != len(positions):
            raise ValueError('CRF 预测序列长度与输入不一致')
        for pos, label in zip(positions, seq_pred):
            predictions[pos] = str(label)
    return predictions


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    result = df.copy()
    result['prediction'] = _predict_frame(bundle, df)
    write_table(result, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    label = bundle.get('label') or args.label
    if not label or label not in df.columns:
        raise ValueError('evaluate 模式需要数据中包含标签列（--label）')
    predictions = _predict_frame(bundle, df)
    metrics = classification_metrics(df[label].astype(str).tolist(), predictions)
    write_json(metrics, args.metrics_path)
    return metrics
