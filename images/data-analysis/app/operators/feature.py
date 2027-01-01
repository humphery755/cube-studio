"""特征算子（scikit-learn 编码/分箱/标准化 + pandas 组织输出）。"""
import pandas as pd

from . import _utils


def _check_columns(df, cols, op_name):
    missing = [col for col in cols if col not in df.columns]
    if missing:
        raise ValueError('%s 列不存在: %s' % (op_name, ','.join(missing)))


def one_hot_encode(ctx, upstream, columns='', drop_first='0', **params):
    cols = _utils.split_cols(columns)
    if not cols:
        raise ValueError('one_hot_encode 缺少 columns 参数')
    df = _utils.first_df(upstream)
    _check_columns(df, cols, 'one_hot_encode')
    from sklearn.preprocessing import OneHotEncoder
    encoder = OneHotEncoder(
        handle_unknown='ignore', sparse_output=False,
        drop='first' if _utils.parse_bool(drop_first) else None,
    )
    matrix = encoder.fit_transform(df[cols].astype(str))
    names = list(encoder.get_feature_names_out(cols))
    encoded = pd.DataFrame(matrix, columns=names, index=df.index)
    rest = df.drop(columns=cols)
    return pd.concat([rest, encoded], axis=1)


def label_encode(ctx, upstream, columns='', **params):
    cols = _utils.split_cols(columns)
    if not cols:
        raise ValueError('label_encode 缺少 columns 参数')
    df = _utils.first_df(upstream)
    _check_columns(df, cols, 'label_encode')
    from sklearn.preprocessing import OrdinalEncoder
    encoder = OrdinalEncoder(handle_unknown='use_encoded_value', unknown_value=-1)
    out = df.copy()
    out[cols] = encoder.fit_transform(out[cols].astype(str))
    return out


def discretize_bins(ctx, upstream, column='', n_bins='5', strategy='quantile',
                    output_col='', **params):
    if not column:
        raise ValueError('discretize_bins 缺少 column 参数')
    df = _utils.first_df(upstream)
    _check_columns(df, [column], 'discretize_bins')
    if strategy not in ('uniform', 'quantile', 'kmeans'):
        raise ValueError('discretize_bins 不支持的 strategy: %r' % strategy)
    from sklearn.preprocessing import KBinsDiscretizer
    bins = _utils.parse_int(n_bins, 5)
    encoder = KBinsDiscretizer(n_bins=bins, encode='ordinal', strategy=strategy)
    matrix = encoder.fit_transform(df[[column]].astype(float))
    out = df.copy()
    out[output_col or ('%s_bin' % column)] = matrix[:, 0].astype(int)
    return out


def standard_scale(ctx, upstream, columns='', **params):
    df = _utils.first_df(upstream)
    cols = _utils.split_cols(columns) or df.select_dtypes(include='number').columns.tolist()
    if not cols:
        raise ValueError('standard_scale 没有可缩放数值列')
    _check_columns(df, cols, 'standard_scale')
    from sklearn.preprocessing import StandardScaler
    scaler = StandardScaler()
    out = df.copy()
    out[cols] = scaler.fit_transform(out[cols].astype(float))
    return out
