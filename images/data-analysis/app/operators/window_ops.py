"""窗口算子（DuckDB 窗口 SQL）：排名、累计求和、前后偏移、滑动平均。"""
from . import _utils


def _partition_clause(partition_by):
    cols = _utils.split_cols(partition_by)
    if not cols:
        return ''
    return 'PARTITION BY ' + ', '.join(_utils.quote_ident(col) for col in cols)


def _order_clause(order_by):
    parts = []
    for item in _utils.split_cols(order_by):
        tokens = item.split()
        col = tokens[0]
        direction = ''
        if len(tokens) > 1:
            word = tokens[1].lower()
            if word not in ('asc', 'desc'):
                raise ValueError('窗口排序方向仅支持 asc/desc: %r' % item)
            direction = ' ' + word.upper()
        parts.append(_utils.quote_ident(col) + direction)
    return ', '.join(parts)


def _over(partition_by, order_by, frame=''):
    parts = []
    partition = _partition_clause(partition_by)
    if partition:
        parts.append(partition)
    order = _order_clause(order_by)
    if order:
        parts.append('ORDER BY ' + order)
    if frame:
        parts.append(frame)
    if not parts:
        raise ValueError('窗口算子需要 partition_by 或 order_by')
    return 'OVER (' + ' '.join(parts) + ')'


def _window_select(df, expression, output_col, over_clause):
    if not output_col:
        raise ValueError('窗口算子缺少 output_col 参数')
    sql = 'SELECT *, %s AS %s FROM df %s' % (
        expression, _utils.quote_ident(output_col), over_clause)
    return _utils.duckdb_query_df(df, sql)


def window_rank(ctx, upstream, partition_by='', order_by='', method='row_number', output_col='rn', **params):
    df = _utils.first_df(upstream)
    if method not in ('row_number', 'rank', 'dense_rank'):
        raise ValueError('window_rank 不支持的 method: %r' % method)
    if not _utils.split_cols(order_by):
        raise ValueError('window_rank 需要 order_by 参数')
    over = _over(partition_by, order_by)
    return _window_select(df, '%s()' % method.upper(), output_col, over)


def window_cumsum(ctx, upstream, value_col='', partition_by='', order_by='', output_col='cumsum', **params):
    df = _utils.first_df(upstream)
    if not value_col:
        raise ValueError('window_cumsum 缺少 value_col 参数')
    if not _utils.split_cols(order_by):
        raise ValueError('window_cumsum 需要 order_by 参数')
    over = _over(partition_by, order_by)
    return _window_select(df, 'SUM(%s)' % _utils.quote_ident(value_col), output_col, over)


def window_lag_lead(ctx, upstream, column='', direction='lag', offset='1', partition_by='',
                    order_by='', output_col='', **params):
    df = _utils.first_df(upstream)
    if not column:
        raise ValueError('window_lag_lead 缺少 column 参数')
    if direction not in ('lag', 'lead'):
        raise ValueError('window_lag_lead direction 仅支持 lag/lead: %r' % direction)
    offset_value = _utils.parse_int(offset, 1)
    if offset_value < 1:
        raise ValueError('window_lag_lead offset 需为正整数: %r' % offset)
    if not _utils.split_cols(order_by):
        raise ValueError('window_lag_lead 需要 order_by 参数')
    over = _over(partition_by, order_by)
    alias = output_col or '%s_%s' % (direction, column)
    expression = '%s(%s, %d)' % (direction.upper(), _utils.quote_ident(column), offset_value)
    return _window_select(df, expression, alias, over)


def window_rolling_mean(ctx, upstream, column='', window_size='3', partition_by='',
                        order_by='', output_col='rolling_mean', **params):
    df = _utils.first_df(upstream)
    if not column:
        raise ValueError('window_rolling_mean 缺少 column 参数')
    size = _utils.parse_int(window_size, 3)
    if size < 1:
        raise ValueError('window_rolling_mean window_size 需为正整数: %r' % window_size)
    if not _utils.split_cols(order_by):
        raise ValueError('window_rolling_mean 需要 order_by 参数')
    frame = 'ROWS BETWEEN %d PRECEDING AND CURRENT ROW' % (size - 1)
    over = _over(partition_by, order_by, frame)
    return _window_select(df, 'AVG(%s)' % _utils.quote_ident(column), output_col, over)
