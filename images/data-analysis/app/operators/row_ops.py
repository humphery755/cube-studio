"""行操作算子（pandas）：过滤、采样、去重、排序、截断、去空、数组列展开。"""
from . import _utils


def filter_rows(ctx, upstream, condition='', **params):
    if not condition:
        raise ValueError('filter_rows 缺少 condition 参数')
    df = _utils.first_df(upstream)
    return df.query(condition)


def sample_rows(ctx, upstream, n='10', frac='', seed='', **params):
    df = _utils.first_df(upstream)
    random_state = _utils.parse_int(seed, 0) if str(seed).strip() else None
    if str(frac).strip():
        frac_value = float(frac)
        if not 0 < frac_value <= 1:
            raise ValueError('sample_rows frac 需在 (0, 1]: %r' % frac)
        return df.sample(frac=frac_value, random_state=random_state)
    count = _utils.parse_int(n, 10)
    if count < 1:
        raise ValueError('sample_rows n 需为正整数: %r' % n)
    return df.sample(n=min(count, len(df)), random_state=random_state)


def drop_duplicates(ctx, upstream, subset='', keep='first', **params):
    df = _utils.first_df(upstream)
    cols = _utils.split_cols(subset) or None
    keep_value = keep if keep in ('first', 'last') else False
    return df.drop_duplicates(subset=cols, keep=keep_value)


def sort_rows(ctx, upstream, by='', ascending='1', **params):
    cols = _utils.split_cols(by)
    if not cols:
        raise ValueError('sort_rows 缺少 by 参数')
    df = _utils.first_df(upstream)
    asc_parts = _utils.split_cols(ascending) or ['1']
    if len(asc_parts) == 1:
        ascending_value = _utils.parse_bool(asc_parts[0], True)
    else:
        ascending_value = [_utils.parse_bool(item, True) for item in asc_parts]
    return df.sort_values(by=cols, ascending=ascending_value)


def limit_rows(ctx, upstream, n='100', **params):
    df = _utils.first_df(upstream)
    count = _utils.parse_int(n, 100)
    if count < 0:
        raise ValueError('limit_rows n 不能为负: %r' % n)
    return df.head(count)


def drop_null_rows(ctx, upstream, subset='', how='any', **params):
    df = _utils.first_df(upstream)
    if how not in ('any', 'all'):
        raise ValueError('drop_null_rows how 仅支持 any/all: %r' % how)
    cols = _utils.split_cols(subset) or None
    return df.dropna(subset=cols, how=how)


def explode_column(ctx, upstream, column='', **params):
    df = _utils.first_df(upstream)
    if not column:
        raise ValueError('explode_column 缺少 column 参数')
    if column not in df.columns:
        raise ValueError('explode_column 列不存在: %s' % column)
    return df.explode(column)
