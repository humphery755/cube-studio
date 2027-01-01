# -*- coding: utf-8 -*-
"""最大熵分类（scikit-learn，BSD-3，薄封装）

特征模板：CountVectorizer（1..ngram_max 阶 ngram，词袋特征），分类器为
LogisticRegression（多项最大熵分类）。文本列由 --text_col 指定。
模型 bundle：{algorithm, text_col, label, pipeline, label_encoder, metrics}。
"""
from metrics import classification_metrics
from table_io import ensure_parent, read_table, write_json, write_table


def _build_pipeline(args):
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    if args.ngram_max < 1:
        raise ValueError('--ngram_max 必须 >= 1')
    if args.C <= 0:
        raise ValueError('--C 必须为正数')
    vectorizer = CountVectorizer(
        lowercase=True,
        ngram_range=(1, args.ngram_max),
        max_features=args.max_features if args.max_features and args.max_features > 0 else None,
        # 保留单字符 token：中文按字切分/单字母特征不被默认的 \w\w+ 规则丢弃
        token_pattern=r'(?u)\b\w+\b',
    )
    classifier = LogisticRegression(C=args.C, max_iter=args.max_iter, random_state=args.random_state)
    return Pipeline([('vec', vectorizer), ('clf', classifier)])


def _check_columns(df, text_col, label=None):
    if text_col not in df.columns:
        raise ValueError('文本列不存在: %s（可用列: %s）' % (text_col, ','.join(map(str, df.columns))))
    if label is not None and label not in df.columns:
        raise ValueError('标签列不存在: %s' % label)
    texts = df[text_col].astype(str)
    if (texts.str.strip() == '').all():
        raise ValueError('文本列 %s 全为空，无法构建特征' % text_col)


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'text_col', 'label', 'pipeline', 'label_encoder'):
        if key not in bundle:
            raise ValueError('模型文件不是 mem 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _predict_labels(bundle, df):
    text_col = bundle['text_col']
    if text_col not in df.columns:
        raise ValueError('数据缺少文本列: %s' % text_col)
    predicted = bundle['pipeline'].predict(df[text_col].astype(str))
    if bundle.get('label_encoder') is not None:
        predicted = bundle['label_encoder'].inverse_transform(predicted)
    return predicted


def train(args):
    import joblib
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import LabelEncoder
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.label:
        raise ValueError('train 模式必须提供 --label')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    _check_columns(df, args.text_col, args.label)
    texts = df[args.text_col].astype(str)
    labels = df[args.label]
    pipeline = _build_pipeline(args)
    label_encoder = LabelEncoder()
    y = label_encoder.fit_transform(labels)
    metrics = {}
    if 0 < args.test_size < 1:
        X_train, X_test, y_train, y_test = train_test_split(
            texts, y, test_size=args.test_size, random_state=args.random_state)
        pipeline.fit(X_train, y_train)
        metrics = classification_metrics(
            label_encoder.inverse_transform(y_test), label_encoder.inverse_transform(pipeline.predict(X_test)))
    elif args.test_size == 0:
        pipeline.fit(texts, y)
        metrics = classification_metrics(
            label_encoder.inverse_transform(y), label_encoder.inverse_transform(pipeline.predict(texts)))
    else:
        raise ValueError('--test_size 必须在 [0, 1) 区间，当前: %s' % args.test_size)
    bundle = {'algorithm': 'mem', 'text_col': args.text_col, 'label': args.label,
              'pipeline': pipeline, 'label_encoder': label_encoder, 'metrics': metrics}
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
    metrics = classification_metrics(df[label].tolist(), _predict_labels(bundle, df).tolist())
    write_json(metrics, args.metrics_path)
    return metrics
