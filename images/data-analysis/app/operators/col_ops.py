"""列操作算子（pandas）：选列、删列、重命名、派生列、类型转换、缺失填充、字符串变换。"""
import pandas as pd

from . import _utils


def select_columns(ctx, upstream, columns='', **params):
    cols = _utils.split_cols(columns)
    if not cols:
        raise ValueError('select_columns 缺少 columns 参数')
    df = _utils.first_df(upstream)
    missing = [col for col in cols if col not in df.columns]
    if missing:
        raise ValueError('select_columns 列不存在: %s' % ','.join(missing))
    return df[cols].copy()


def drop_columns(ctx, upstream, columns='', **params):
    cols = _utils.split_cols(columns)
    if not cols:
        raise ValueError('drop_columns 缺少 columns 参数')
    df = _utils.first_df(upstream)
    missing = [col for col in cols if col not in df.columns]
    if missing:
        raise ValueError('drop_columns 列不存在: %s' % ','.join(missing))
    return df.drop(columns=cols)


def rename_columns(ctx, upstream, mapping='', **params):
    rename_map = _utils.parse_json(mapping, None, 'mapping')
    if not isinstance(rename_map, dict) or not rename_map:
        raise ValueError('rename_columns mapping 需为非空 JSON 对象')
    df = _utils.first_df(upstream)
    return df.rename(columns=rename_map)


def add_column(ctx, upstream, name='', expression='', **params):
    if not name:
        raise ValueError('add_column 缺少 name 参数')
    if not expression:
        raise ValueError('add_column 缺少 expression 参数')
    df = _utils.first_df(upstream)
    out = df.copy()
    out[name] = df.eval(expression)
    return out


_DTYPE_MAP = {'int': 'int64', 'float': 'float64', 'str': 'str', 'string': 'string',
              'datetime': 'datetime64[ns]', 'bool': 'bool'}


def cast_types(ctx, upstream, column='', dtype='str', **params):
    df = _utils.first_df(upstream)
    if not column:
        raise ValueError('cast_types 缺少 column 参数')
    if column not in df.columns:
        raise ValueError('cast_types 列不存在: %s' % column)
    if dtype not in _DTYPE_MAP:
        raise ValueError('cast_types 不支持的 dtype: %r' % dtype)
    out = df.copy()
    series = out[column]
    if dtype == 'datetime':
        out[column] = pd.to_datetime(series)
    elif dtype == 'int':
        out[column] = pd.to_numeric(series).astype('int64')
    elif dtype == 'float':
        out[column] = pd.to_numeric(series).astype('float64')
    elif dtype in ('str', 'string'):
        out[column] = series.astype(str)
    else:
        out[column] = series.map(
            lambda value: _utils.parse_bool(value) if isinstance(value, str) else bool(value))
    return out


def _typed_fill_value(series, value):
    if pd.api.types.is_numeric_dtype(series):
        number = float(value)
        return int(number) if number.is_integer() else number
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(value)
    return value


def fill_missing(ctx, upstream, columns='', method='value', value='', **params):
    df = _utils.first_df(upstream)
    targets = _utils.split_cols(columns) or list(df.columns)
    missing = [col for col in targets if col not in df.columns]
    if missing:
        raise ValueError('fill_missing 列不存在: %s' % ','.join(missing))
    if method == 'drop':
        return df.dropna(subset=targets)
    out = df.copy()
    if method == 'value':
        for col in targets:
            out[col] = out[col].fillna(_typed_fill_value(out[col], value))
    elif method in ('ffill', 'bfill'):
        out[targets] = out[targets].ffill() if method == 'ffill' else out[targets].bfill()
    elif method in ('mean', 'median'):
        for col in targets:
            if not pd.api.types.is_numeric_dtype(out[col]):
                raise ValueError('fill_missing method=%s 仅支持数值列: %s' % (method, col))
            fill_value = out[col].mean() if method == 'mean' else out[col].median()
            out[col] = out[col].fillna(fill_value)
    else:
        raise ValueError('fill_missing 不支持的 method: %r' % method)
    return out


def string_transform(ctx, upstream, column='', operation='lower', arg1='', arg2='', **params):
    df = _utils.first_df(upstream)
    if not column:
        raise ValueError('string_transform 缺少 column 参数')
    if column not in df.columns:
        raise ValueError('string_transform 列不存在: %s' % column)
    out = df.copy()
    text = out[column].astype('string')
    if operation == 'lower':
        result = text.str.lower()
    elif operation == 'upper':
        result = text.str.upper()
    elif operation == 'strip':
        result = text.str.strip()
    elif operation == 'replace':
        result = text.str.replace(arg1, arg2, regex=False)
    elif operation == 'regex_extract':
        extracted = text.str.extract(arg1)
        result = extracted.iloc[:, 0] if isinstance(extracted, pd.DataFrame) else extracted
    elif operation == 'len':
        result = text.str.len()
    elif operation == 'substr':
        start = int(arg1) if str(arg1).strip() != '' else 0
        end = int(arg2) if str(arg2).strip() != '' else None
        result = text.str.slice(start, end)
    else:
        raise ValueError('string_transform 不支持的 operation: %r' % operation)
    out[column] = result
    return out
