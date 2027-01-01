"""流程控制算子：条件分流、行数断言、延迟等待。"""
import time

from . import _utils


def branch_filter(ctx, upstream, condition='', output='matched', **params):
    if not condition:
        raise ValueError('branch_filter 缺少 condition 参数')
    if output not in ('matched', 'unmatched'):
        raise ValueError('branch_filter output 仅支持 matched/unmatched: %r' % output)
    df = _utils.first_df(upstream)
    mask = df.eval(condition)
    return df[mask] if output == 'matched' else df[~mask]


def assert_rows(ctx, upstream, min_rows='1', max_rows='', **params):
    df = _utils.first_df(upstream)
    minimum = _utils.parse_int(min_rows, 1)
    rows = len(df)
    if rows < minimum:
        raise RuntimeError('assert_rows 校验失败：当前 %d 行，小于最小行数 %d' % (rows, minimum))
    if str(max_rows).strip():
        maximum = _utils.parse_int(max_rows, 0)
        if rows > maximum:
            raise RuntimeError('assert_rows 校验失败：当前 %d 行，超过最大行数 %d' % (rows, maximum))
    return df


def wait_delay(ctx, upstream, seconds='1', **params):
    delay = float(seconds)
    if delay < 0:
        raise ValueError('wait_delay seconds 不能为负: %r' % seconds)
    time.sleep(delay)
    if not upstream:
        return None
    return next(iter(upstream.values()))
