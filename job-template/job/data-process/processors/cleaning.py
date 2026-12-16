"""数据清洗算子：去重、高缺失列删除、单一值列删除、缺失值填充、异常值检测"""
import pandas as pd

from processors import register, single_input
from table_io import resolve_columns

_KEEP_MAP = {'first': 'first', 'last': 'last', 'none': False}


@register('drop_duplicates')
def drop_duplicates(args, dfs):
    df = single_input(dfs, 'drop_duplicates')
    subset = resolve_columns(df, args.subset) if args.subset else None
    keep = _KEEP_MAP.get(args.keep or 'first')
    if keep is None:
        raise ValueError('--keep 只支持 first/last/none，当前: %s' % args.keep)
    return {'output.csv': df.drop_duplicates(subset=subset, keep=keep)}


@register('drop_high_missing')
def drop_high_missing(args, dfs):
    df = single_input(dfs, 'drop_high_missing')
    threshold = 0.5 if args.threshold is None else args.threshold
    columns = resolve_columns(df, args.columns)
    # 严格大于阈值才删除（等于阈值时保留）
    to_drop = [c for c in columns if df[c].isna().mean() > threshold]
    return {'output.csv': df.drop(columns=to_drop)}


@register('drop_stablize')
def drop_stablize(args, dfs):
    df = single_input(dfs, 'drop_stablize')
    threshold = 0.95 if args.threshold is None else args.threshold
    columns = resolve_columns(df, args.columns)
    if not len(df):
        return {'output.csv': df}
    to_drop = [c for c in columns if df[c].value_counts(dropna=False).max() / len(df) > threshold]
    return {'output.csv': df.drop(columns=to_drop)}


@register('fill_missing')
def fill_missing(args, dfs):
    df = single_input(dfs, 'fill_missing').copy()
    strategy = args.strategy or 'mean'
    columns = resolve_columns(df, args.columns)
    if strategy in ('mean', 'median'):
        non_numeric = [c for c in columns
                       if not pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_bool_dtype(df[c])]
        if non_numeric:
            raise ValueError('%s 策略只能作用于数值列，非数值列: %s' % (
                strategy, ','.join(map(str, non_numeric))))
        for col in columns:
            value = df[col].mean() if strategy == 'mean' else df[col].median()
            df[col] = df[col].fillna(value)
    elif strategy == 'mode':
        for col in columns:
            modes = df[col].mode(dropna=True)
            if len(modes):
                df[col] = df[col].fillna(modes.iloc[0])
    elif strategy == 'constant':
        if args.fill_value is None or args.fill_value == '':
            raise ValueError('constant 策略必须提供 --fill_value')
        for col in columns:
            df[col] = df[col].fillna(args.fill_value)
    elif strategy == 'ffill':
        df[columns] = df[columns].ffill()
    elif strategy == 'bfill':
        df[columns] = df[columns].bfill()
    else:
        raise ValueError('--strategy 只支持 mean/median/mode/constant/ffill/bfill，当前: %s' % strategy)
    return {'output.csv': df}


@register('outlier_detection')
def outlier_detection(args, dfs):
    df = single_input(dfs, 'outlier_detection').copy()
    method = args.method or 'zscore'
    action = args.action or 'remove'
    columns = resolve_columns(df, args.columns, numeric_only=True)
    if not columns:
        raise ValueError('没有可用于异常值检测的数值列')
    if method not in ('zscore', 'iqr'):
        raise ValueError('--method 只支持 zscore/iqr，当前: %s' % method)

    mask = pd.Series(False, index=df.index)
    bounds = {}
    for col in columns:
        s = df[col]
        if method == 'zscore':
            threshold = 3.0 if args.threshold is None else args.threshold
            std = s.std()
            if pd.isna(std) or std == 0:
                continue
            mean = s.mean()
            col_mask = (s - mean).abs() / std > threshold
            bounds[col] = (mean - threshold * std, mean + threshold * std)
        else:
            threshold = 1.5 if args.threshold is None else args.threshold
            q1, q3 = s.quantile(0.25), s.quantile(0.75)
            iqr = q3 - q1
            bounds[col] = (q1 - threshold * iqr, q3 + threshold * iqr)
            col_mask = (s < bounds[col][0]) | (s > bounds[col][1])
        mask = mask | col_mask

    if action == 'remove':
        return {'output.csv': df[~mask]}
    if action == 'clip':
        for col, (lo, hi) in bounds.items():
            df[col] = df[col].clip(lower=lo, upper=hi)
        return {'output.csv': df}
    if action == 'flag':
        df['is_outlier'] = mask.astype(int)
        return {'output.csv': df}
    raise ValueError('--action 只支持 remove/clip/flag，当前: %s' % action)
