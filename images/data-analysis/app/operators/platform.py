"""平台算子：读写平台数据集目录中的文件（CSV/JSON 走 DuckDB 或 pandas，Parquet 走 DuckDB/pandas）。"""
import os

from . import _utils

_FORMATS = ('csv', 'parquet', 'json')


def platform_dataset_read(ctx, upstream, path='', format='csv', delimiter=',', **params):
    if not path:
        raise ValueError('platform_dataset_read 缺少 path 参数')
    if format not in _FORMATS:
        raise ValueError('platform_dataset_read 不支持的 format: %r' % format)
    return _utils.read_file(path, format, delimiter=delimiter)


def platform_dataset_write(ctx, upstream, path='', format='csv', **params):
    if not path:
        raise ValueError('platform_dataset_write 缺少 path 参数')
    if format not in _FORMATS:
        raise ValueError('platform_dataset_write 不支持的 format: %r' % format)
    df = _utils.first_df(upstream)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if format == 'csv':
        df.to_csv(path, index=False)
    elif format == 'json':
        df.to_json(path, orient='records', lines=True, force_ascii=False)
    else:
        df.to_parquet(path, index=False)
    return {'path': path, 'format': format, 'rows': int(len(df))}
