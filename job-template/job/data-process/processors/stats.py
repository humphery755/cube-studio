"""统计类算子：全表统计量、相关系数矩阵、特征重要性（含 iv/互信息/方差）"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.feature_selection import mutual_info_classif, mutual_info_regression
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import LabelEncoder
from xgboost import XGBClassifier, XGBRegressor

from processors import register, single_input

_METRIC_COLUMNS = ['column', 'dtype', 'count', 'missing', 'missing_rate', 'nunique',
                   'mean', 'std', 'min', 'q25', 'median', 'q75', 'max']


@register('calculate_metric')
def calculate_metric(args, dfs):
    df = single_input(dfs, 'calculate_metric')
    rows = []
    for col in df.columns:
        s = df[col]
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        desc = s.describe() if numeric else None
        rows.append({
            'column': str(col),
            'dtype': str(s.dtype),
            'count': int(s.count()),
            'missing': int(s.isna().sum()),
            'missing_rate': float(s.isna().mean()) if len(df) else 0.0,
            'nunique': int(s.nunique(dropna=True)),
            'mean': _metric_value(desc, 'mean'),
            'std': _metric_value(desc, 'std'),
            'min': _metric_value(desc, 'min'),
            'q25': _metric_value(desc, '25%'),
            'median': _metric_value(desc, '50%'),
            'q75': _metric_value(desc, '75%'),
            'max': _metric_value(desc, 'max'),
        })
    return {'output.csv': pd.DataFrame(rows, columns=_METRIC_COLUMNS)}


def _metric_value(describe, key):
    if describe is None:
        return None
    value = describe.get(key)
    if value is None or pd.isna(value):
        return None
    return float(value)


@register('calculate_correlation')
def calculate_correlation(args, dfs):
    df = single_input(dfs, 'calculate_correlation')
    method = args.method or 'pearson'
    if method not in ('pearson', 'spearman', 'kendall'):
        raise ValueError('--method 只支持 pearson/spearman/kendall，当前: %s' % method)
    numeric = df.select_dtypes(include='number')
    if numeric.shape[1] < 1:
        raise ValueError('没有可用于相关系数计算的数值列')
    corr = numeric.corr(method=method)
    return {'output.csv': corr.reset_index().rename(columns={'index': 'column'})}


def _is_classification(y):
    if pd.api.types.is_numeric_dtype(y) and not pd.api.types.is_bool_dtype(y):
        return y.nunique(dropna=True) <= 20
    return True


def _dummify_features(df, feature_cols):
    """数值列保持原样，类别列 one-hot 展开；返回展开后的特征矩阵"""
    categorical = [c for c in feature_cols
                   if not pd.api.types.is_numeric_dtype(df[c])]
    return pd.get_dummies(df[feature_cols], columns=categorical)


def _original_importance(importance_by_column, feature_cols):
    """把 one-hot 展开后的重要性按原始列归并（数值列取自身，类别列取其展开列之和）"""
    result = {}
    for col in feature_cols:
        col_str = str(col)
        if col_str in importance_by_column:
            result[col_str] = float(importance_by_column[col_str])
        else:
            total = sum(value for name, value in importance_by_column.items()
                        if name.startswith(col_str + '_'))
            result[col_str] = float(total)
    return result


def _information_value(feature, label):
    """二分类 IV：数值列等频分箱（最多 10 箱），类别列直接分组"""
    classes = sorted(pd.unique(label.dropna()))
    if len(classes) != 2:
        raise ValueError('iv 指标只支持二分类标签，当前类别数: %d' % len(classes))
    positive_class = classes[1]
    y = (label == positive_class).astype(int)

    binned = feature
    if pd.api.types.is_numeric_dtype(feature) and not pd.api.types.is_bool_dtype(feature):
        bins = min(10, max(2, int(feature.nunique(dropna=True))))
        binned = pd.qcut(feature.rank(method='first'), q=bins, duplicates='drop')
    grouped = pd.DataFrame({'bin': binned, 'y': y}).dropna().groupby('bin')['y'].agg(['sum', 'count'])
    positive = grouped['sum'].clip(lower=0.5)
    negative = (grouped['count'] - grouped['sum']).clip(lower=0.5)
    positive_rate = positive / positive.sum()
    negative_rate = negative / negative.sum()
    woe = np.log(positive_rate / negative_rate)
    return float(((positive_rate - negative_rate) * woe).sum())


def _mutual_information(feature, label, classification):
    data = feature.copy()
    if not pd.api.types.is_numeric_dtype(data):
        data = pd.Series(pd.factorize(data)[0], index=data.index)
    if pd.api.types.is_numeric_dtype(data):
        data = data.fillna(data.median())
    else:
        data = data.fillna(0)
    matrix = data.to_frame()
    if classification:
        return float(mutual_info_classif(matrix, label, random_state=42)[0])
    return float(mutual_info_regression(matrix, label, random_state=42)[0])


@register('feature_importance')
def feature_importance(args, dfs):
    df = single_input(dfs, 'feature_importance')
    label = args.label
    if not label:
        raise ValueError('feature_importance 必须提供 --label（目标列）')
    if label not in df.columns:
        raise ValueError('标签列不存在: %s' % label)

    y = df[label]
    classification = _is_classification(y)
    feature_cols = [c for c in df.columns if c != label]
    if not feature_cols:
        raise ValueError('除标签列外没有可用于评估的特征列')

    method = args.method or 'random_forest'
    X = _dummify_features(df, feature_cols).fillna(0)
    if classification:
        models = {
            'random_forest': RandomForestClassifier(n_estimators=100, random_state=42),
            'logistic_regression': LogisticRegression(max_iter=1000),
            'xgboost': XGBClassifier(eval_metric='logloss', random_state=42),
        }
    else:
        models = {
            'random_forest': RandomForestRegressor(n_estimators=100, random_state=42),
            'xgboost': XGBRegressor(random_state=42),
        }
        if method == 'logistic_regression':
            raise ValueError('logistic_regression 仅支持分类标签')
    if method not in models:
        raise ValueError('--method 只支持 random_forest/logistic_regression/xgboost，当前: %s' % method)
    model = models[method]
    if method == 'xgboost':
        # xgboost 要求分类标签是 0..n-1 的整数
        model.fit(X, pd.Series(LabelEncoder().fit_transform(y), index=y.index))
    else:
        model.fit(X, y)

    if hasattr(model, 'feature_importances_'):
        raw = dict(zip(X.columns, model.feature_importances_))
    elif model.coef_.ndim == 1:
        raw = dict(zip(X.columns, abs(model.coef_)))
    else:
        raw = dict(zip(X.columns, abs(model.coef_).mean(axis=0)))
    importance_by_column = _original_importance(raw, feature_cols)

    result = pd.DataFrame({
        'feature': list(importance_by_column),
        'importance': list(importance_by_column.values()),
    }).sort_values('importance', ascending=False).reset_index(drop=True)

    metrics = [m.strip() for m in str(args.metrics or '').split(',') if m.strip()]
    unknown = [m for m in metrics if m not in ('iv', 'mutual_info', 'variance')]
    if unknown:
        raise ValueError('--metrics 只支持 iv/mutual_info/variance，未知: %s' % ','.join(unknown))
    for metric in metrics:
        values = []
        for feature in result['feature']:
            series = df[feature]
            if metric == 'iv':
                values.append(_information_value(series, y))
            elif metric == 'mutual_info':
                values.append(_mutual_information(series, y, classification))
            else:
                if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
                    values.append(float(series.var()))
                else:
                    values.append(None)
        result[metric] = values
    return {'output.csv': result}
