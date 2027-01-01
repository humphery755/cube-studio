"""机器学习算子（scikit-learn）：切分、线性回归、随机森林分类、KMeans 聚类。"""
import pandas as pd

from . import _utils


def _int_or_none(value):
    if value is None or str(value).strip() == '':
        return None
    return int(str(value).strip())


def _feature_columns(df, target, features):
    cols = _utils.split_cols(features)
    if cols:
        missing = [col for col in cols if col not in df.columns]
        if missing:
            raise ValueError('特征列不存在: %s' % ','.join(missing))
        return cols
    numeric = df.select_dtypes(include='number').columns.tolist()
    return [col for col in numeric if col != target]


def _prepare_xy(df, target, features):
    if not target:
        raise ValueError('缺少 target 参数')
    if target not in df.columns:
        raise ValueError('目标列不存在: %s' % target)
    cols = _feature_columns(df, target, features)
    if not cols:
        raise ValueError('没有可用特征列')
    data = df[cols + [target]].dropna()
    if len(data) < 2:
        raise ValueError('有效样本不足 2 行，无法训练')
    return data[cols].astype(float), data[target], cols, len(data)


def train_test_split(ctx, upstream, test_size='0.2', random_state='42', **params):
    df = _utils.first_df(upstream)
    from sklearn.model_selection import train_test_split as sk_split
    ratio = float(test_size)
    if not 0 < ratio < 1:
        raise ValueError('train_test_split test_size 需在 (0, 1): %r' % test_size)
    train, test = sk_split(df, test_size=ratio, random_state=_int_or_none(random_state))
    return {'train': train, 'test': test, 'train_rows': len(train), 'test_rows': len(test)}


def linear_regression(ctx, upstream, target='', features='', fit_intercept='1', **params):
    df = _utils.first_df(upstream)
    x_data, y_data, cols, samples = _prepare_xy(df, target, features)
    from sklearn.linear_model import LinearRegression
    model = LinearRegression(fit_intercept=_utils.parse_bool(fit_intercept, True))
    model.fit(x_data, y_data.astype(float))
    r2 = model.score(x_data, y_data.astype(float))
    return {
        'model': 'LinearRegression',
        'target': target,
        'features': cols,
        'coef': {col: float(coef) for col, coef in zip(cols, model.coef_)},
        'intercept': float(model.intercept_) if model.intercept_ is not None else 0.0,
        'r2': float(r2),
        'n_samples': int(samples),
    }


def random_forest_classifier(ctx, upstream, target='', features='', n_estimators='100',
                             max_depth='', random_state='42', **params):
    df = _utils.first_df(upstream)
    x_data, y_data, cols, samples = _prepare_xy(df, target, features)
    from sklearn.ensemble import RandomForestClassifier
    model = RandomForestClassifier(
        n_estimators=_utils.parse_int(n_estimators, 100),
        max_depth=_int_or_none(max_depth),
        random_state=_int_or_none(random_state) or 0,
    )
    model.fit(x_data, y_data.astype(str))
    return {
        'model': 'RandomForestClassifier',
        'target': target,
        'features': cols,
        'accuracy': float(model.score(x_data, y_data.astype(str))),
        'feature_importance': {
            col: float(value) for col, value in zip(cols, model.feature_importances_)
        },
        'classes': [str(item) for item in model.classes_],
        'n_samples': int(samples),
    }


def kmeans_cluster(ctx, upstream, columns='', n_clusters='3', random_state='42',
                   output_col='cluster', **params):
    df = _utils.first_df(upstream)
    cols = _utils.split_cols(columns) or df.select_dtypes(include='number').columns.tolist()
    if not cols:
        raise ValueError('kmeans_cluster 没有可用数值列')
    missing = [col for col in cols if col not in df.columns]
    if missing:
        raise ValueError('kmeans_cluster 列不存在: %s' % ','.join(missing))
    valid = df[cols].dropna()
    clusters = _utils.parse_int(n_clusters, 3)
    if clusters < 1:
        raise ValueError('kmeans_cluster n_clusters 需为正整数: %r' % n_clusters)
    if len(valid) < clusters:
        raise ValueError('kmeans_cluster 有效样本数 %d 小于聚类数 %d' % (len(valid), clusters))
    from sklearn.cluster import KMeans
    model = KMeans(n_clusters=clusters, random_state=_int_or_none(random_state) or 0, n_init=10)
    labels = model.fit_predict(valid.astype(float))
    out = df.copy()
    out[output_col] = None
    out.loc[valid.index, output_col] = labels
    return out
