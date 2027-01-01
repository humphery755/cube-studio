"""算子返回值预览序列化：DataFrame 取 head + dtypes + shape，嵌套 dict/标量递归转 JSON 安全结构。"""
import datetime
import math

import numpy as np
import pandas as pd

HEAD_ROWS = 50


def _sanitize(value):
    if value is None:
        return None
    if value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (pd.Timestamp, datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, (str, int, bool)):
        return value
    if value is None:
        return None
    return str(value)


def _sanitize_row(row):
    return {str(key): _sanitize(val) for key, val in row.items()}


def _dataframe_preview(df):
    head = df.head(HEAD_ROWS)
    return {
        'type': 'dataframe',
        'columns': [str(col) for col in df.columns],
        'dtypes': {str(col): str(dtype) for col, dtype in df.dtypes.items()},
        'shape': [int(df.shape[0]), int(df.shape[1])],
        'rows': [_sanitize_row(row) for row in head.to_dict(orient='records')],
    }


def to_preview(value):
    if isinstance(value, pd.DataFrame):
        return _dataframe_preview(value)
    if isinstance(value, pd.Series):
        return _dataframe_preview(value.to_frame())
    if isinstance(value, dict):
        return {'type': 'dict', 'value': {str(key): to_preview(val) for key, val in value.items()}}
    if isinstance(value, (list, tuple)):
        return {'type': 'list', 'value': [to_preview(item) for item in value]}
    if hasattr(value, 'get_params') and callable(value.get_params):
        return {'type': 'model', 'class': type(value).__name__, 'params': to_preview(value.get_params())}
    return {'type': 'scalar', 'value': _sanitize(value)}
