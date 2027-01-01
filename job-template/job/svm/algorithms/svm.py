# -*- coding: utf-8 -*-
"""支持向量机分类/回归（scikit-learn SVC/SVR，BSD-3，薄封装）

预处理：数值列直通 + 类别列 OneHotEncoder(handle_unknown='ignore')；分类标签经
LabelEncoder 编码，预测输出还原原始标签。
模型 bundle：{algorithm, task_type, features, label, pipeline, label_encoder, metrics}。
"""
from metrics import classification_metrics, regression_metrics
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _task_type(algorithm):
    if algorithm == 'svc':
        return 'classification'
    if algorithm == 'svr':
        return 'regression'
    raise ValueError('未知算法: %s（已注册: svc/svr）' % algorithm)


def _make_estimator(args):
    from sklearn.svm import SVC, SVR
    if args.kernel not in ('linear', 'poly', 'rbf', 'sigmoid'):
        raise ValueError('不支持的 --kernel: %s（linear/poly/rbf/sigmoid）' % args.kernel)
    if args.C <= 0:
        raise ValueError('--C 必须为正数')
    if args.algorithm == 'svc':
        return SVC(kernel=args.kernel, C=args.C, gamma=args.gamma, random_state=args.random_state)
    if args.algorithm == 'svr':
        if args.epsilon < 0:
            raise ValueError('--epsilon 不能为负')
        return SVR(kernel=args.kernel, C=args.C, gamma=args.gamma, epsilon=args.epsilon)
    raise ValueError('未知算法: %s（已注册: svc/svr）' % args.algorithm)


def _build_pipeline(estimator, features_df):
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder
    numeric = [c for c in features_df.columns
               if pd.api.types.is_numeric_dtype(features_df[c])
               and not pd.api.types.is_bool_dtype(features_df[c])]
    categorical = [c for c in features_df.columns if c not in numeric]
    transformer = ColumnTransformer([
        ('num', 'passthrough', numeric),
        ('cat', OneHotEncoder(handle_unknown='ignore'), categorical),
    ])
    return Pipeline([('prep', transformer), ('model', estimator)])


def _supervised_features(df, label, features):
    if not label:
        raise ValueError('监督学习必须提供 --label')
    if label not in df.columns:
        raise ValueError('标签列不存在: %s' % label)
    if features and str(features).strip():
        columns = [c for c in resolve_columns(df, features) if c != label]
    else:
        columns = [c for c in df.columns if c != label]
    if not columns:
        raise ValueError('没有可用于训练的特征列')
    return columns, label


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'task_type', 'features', 'label', 'pipeline'):
        if key not in bundle:
            raise ValueError('模型文件不是 svm 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _predict_labels(bundle, df):
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    predicted = bundle['pipeline'].predict(df[bundle['features']])
    if bundle.get('label_encoder') is not None:
        predicted = bundle['label_encoder'].inverse_transform(predicted)
    return predicted


def _metric_fn(task_type, y_true, y_pred):
    if task_type == 'classification':
        return classification_metrics(y_true, y_pred)
    return regression_metrics(y_true, y_pred)


def train(args):
    import joblib
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import LabelEncoder
    task_type = _task_type(args.algorithm)
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    features, label = _supervised_features(df, args.label, args.features)
    X, y = df[features], df[label]
    pipeline = _build_pipeline(_make_estimator(args), X)
    label_encoder = None
    if task_type == 'classification':
        label_encoder = LabelEncoder()
        y_fit = label_encoder.fit_transform(y)
    else:
        y_fit = y
    metrics = {}
    if 0 < args.test_size < 1:
        X_train, X_test, y_train, y_test = train_test_split(
            X, y_fit, test_size=args.test_size, random_state=args.random_state)
        pipeline.fit(X_train, y_train)
        predicted = pipeline.predict(X_test)
        if label_encoder is not None:
            metrics = _metric_fn(task_type, label_encoder.inverse_transform(y_test),
                                 label_encoder.inverse_transform(predicted))
        else:
            metrics = _metric_fn(task_type, y_test, predicted)
    elif args.test_size == 0:
        pipeline.fit(X, y_fit)
    else:
        raise ValueError('--test_size 必须在 [0, 1) 区间，当前: %s' % args.test_size)
    bundle = {'algorithm': args.algorithm, 'task_type': task_type, 'features': features,
              'label': label, 'pipeline': pipeline, 'label_encoder': label_encoder, 'metrics': metrics}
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
    result = df.copy()
    result['prediction'] = _predict_labels(bundle, df)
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
    metrics = _metric_fn(bundle['task_type'], df[label].tolist(), _predict_labels(bundle, df).tolist())
    write_json(metrics, args.metrics_path)
    return metrics
