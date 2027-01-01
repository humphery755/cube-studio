# -*- coding: utf-8 -*-
"""特征工程变换（scikit-learn + feature-engine，BSD-3，薄封装）

支持变换：
- impute：SimpleImputer 缺失填充（mean/median/most_frequent/constant）
- encode：OneHotEncoder 独热编码（忽略未知类别）
- scale：StandardScaler 标准化
- outlier：feature_engine Winsorizer 异常值截断
- discretize：feature_engine EqualFrequencyDiscretiser 等频分箱

输出结果为未参与变换的原始列 + 变换后的特征列；模型 bundle 保存拟合后的 transformer。
"""
from table_io import ensure_parent, read_table, resolve_columns, write_json, write_table


def _is_numeric(series):
    return series.dtype.kind in 'iuf'


def _feature_columns(df, features):
    columns = resolve_columns(df, features)
    if not columns:
        raise ValueError('没有可用的特征列')
    return columns


def _require_numeric(df, columns, algorithm):
    bad = [c for c in columns if not _is_numeric(df[c])]
    if bad:
        raise ValueError('%s 仅支持数值列，以下列非数值: %s' % (algorithm, ','.join(map(str, bad))))


def _fit_transformer(args, df, columns):
    if args.algorithm == 'impute':
        from sklearn.impute import SimpleImputer
        if args.strategy not in ('mean', 'median', 'most_frequent', 'constant'):
            raise ValueError('不支持的 --strategy: %s（mean/median/most_frequent/constant）' % args.strategy)
        if args.strategy in ('mean', 'median'):
            _require_numeric(df, columns, 'impute(%s)' % args.strategy)
        fill_value = None
        if args.strategy == 'constant':
            if args.fill_value == '':
                raise ValueError('--strategy constant 需要提供 --fill_value')
            fill_value = args.fill_value
            try:
                fill_value = float(fill_value)
            except ValueError:
                fill_value = str(args.fill_value)
        transformer = SimpleImputer(strategy=args.strategy, fill_value=fill_value)
        transformer.fit(df[columns].to_numpy())
        return {'kind': 'sklearn', 'transformer': transformer, 'features': list(columns),
                'output_columns': list(columns), 'cast': None}
    if args.algorithm == 'encode':
        from sklearn.preprocessing import OneHotEncoder
        transformer = OneHotEncoder(handle_unknown='ignore', sparse_output=False)
        transformer.fit(df[columns].astype(str).to_numpy())
        output_columns = [str(name) for name in transformer.get_feature_names_out([str(c) for c in columns])]
        return {'kind': 'sklearn', 'transformer': transformer, 'features': list(columns),
                'output_columns': output_columns, 'cast': 'str'}
    if args.algorithm == 'scale':
        from sklearn.preprocessing import StandardScaler
        _require_numeric(df, columns, 'scale')
        transformer = StandardScaler()
        transformer.fit(df[columns].to_numpy(dtype=float))
        return {'kind': 'sklearn', 'transformer': transformer, 'features': list(columns),
                'output_columns': list(columns), 'cast': 'float'}
    if args.algorithm == 'outlier':
        from feature_engine.outliers import Winsorizer
        _require_numeric(df, columns, 'outlier')
        if args.capping_method not in ('quantiles', 'gaussian', 'iqr'):
            raise ValueError('不支持的 --capping_method: %s（quantiles/gaussian/iqr）' % args.capping_method)
        if args.tail not in ('both', 'left', 'right'):
            raise ValueError('不支持的 --tail: %s（both/left/right）' % args.tail)
        if args.capping_method == 'quantiles':
            if not (0 < args.fold < 0.5):
                raise ValueError('--capping_method quantiles 时 --fold 必须在 (0, 0.5) 区间')
        elif args.fold <= 0:
            raise ValueError('--fold 必须为正数')
        transformer = Winsorizer(capping_method=args.capping_method, tail=args.tail,
                                 fold=args.fold, variables=list(columns), add_indicators=False)
        transformer.fit(df[columns].copy())
        return {'kind': 'fe', 'transformer': transformer, 'features': list(columns),
                'output_columns': list(columns), 'cast': None}
    if args.algorithm == 'discretize':
        from feature_engine.discretisation import EqualFrequencyDiscretiser
        _require_numeric(df, columns, 'discretize')
        if args.q < 2:
            raise ValueError('--q 必须 >= 2')
        transformer = EqualFrequencyDiscretiser(q=args.q, variables=list(columns))
        transformer.fit(df[columns].copy())
        return {'kind': 'fe', 'transformer': transformer, 'features': list(columns),
                'output_columns': list(columns), 'cast': None}
    raise ValueError('未知算法: %s（已注册: impute/encode/scale/outlier/discretize）' % args.algorithm)


def _transform(state, df):
    import pandas as pd
    columns = state['features']
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError('数据缺少特征列: %s' % ','.join(map(str, missing)))
    if state['kind'] == 'fe':
        transformed = state['transformer'].transform(df[columns].copy())
        return transformed.reset_index(drop=True)
    raw = df[columns]
    if state.get('cast') == 'str':
        array = raw.astype(str).to_numpy()
    elif state.get('cast') == 'float':
        array = raw.to_numpy(dtype=float)
    else:
        array = raw.to_numpy()
    values = state['transformer'].transform(array)
    return pd.DataFrame(values, columns=state['output_columns'])


def _combine(df, columns, transformed):
    import pandas as pd
    untouched = [c for c in df.columns if c not in columns]
    transformed = transformed.reset_index(drop=True)
    if untouched:
        base = df[untouched].reset_index(drop=True)
        return pd.concat([base, transformed], axis=1)
    return transformed


def _transform_metrics(df, columns, transformed):
    before = float(df[columns].isna().mean().mean()) if columns else 0.0
    after = float(transformed.isna().mean().mean()) if transformed.shape[1] else 0.0
    return {
        'rows': int(len(df)),
        'features_in': int(len(columns)),
        'features_out': int(transformed.shape[1]),
        'missing_rate_before': before,
        'missing_rate_after': after,
    }


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'features', 'state', 'output_columns'):
        if key not in bundle:
            raise ValueError('模型文件不是 feature 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def train(args):
    import joblib
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)
    columns = _feature_columns(df, args.features)
    state = _fit_transformer(args, df, columns)
    transformed = _transform(state, df)
    metrics = _transform_metrics(df, columns, transformed)
    bundle = {'algorithm': args.algorithm, 'features': list(columns), 'state': state,
              'output_columns': list(state['output_columns']), 'metrics': metrics}
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.output:
        write_table(_combine(df, columns, transformed), args.output)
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
    transformed = _transform(bundle['state'], df)
    write_table(_combine(df, bundle['features'], transformed), args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    df = read_table(args.test_data)
    transformed = _transform(bundle['state'], df)
    metrics = _transform_metrics(df, bundle['features'], transformed)
    write_json(metrics, args.metrics_path)
    return metrics
