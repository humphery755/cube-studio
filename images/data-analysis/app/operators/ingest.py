"""数据接入算子：文件读取走 DuckDB 文件函数，Excel 走 pandas+openpyxl，
数据库查询走 SQLAlchemy（MySQL/PostgreSQL）与 pyhive（Hive），HTTP 走 requests。
"""
import pandas as pd

from . import _utils


def csv_read(ctx, upstream, path='', delimiter=',', header='1', **params):
    if not path:
        raise ValueError('csv_read 缺少文件路径参数 path')
    sql = 'SELECT * FROM read_csv_auto(%s, delim=%s, header=%s)' % (
        _utils.quote_str(path),
        _utils.quote_str(delimiter or ','),
        'true' if _utils.parse_bool(header, True) else 'false',
    )
    return _utils.duckdb_query(sql)


def json_read(ctx, upstream, path='', **params):
    if not path:
        raise ValueError('json_read 缺少文件路径参数 path')
    return _utils.duckdb_query('SELECT * FROM read_json_auto(%s)' % _utils.quote_str(path))


def parquet_read(ctx, upstream, path='', **params):
    if not path:
        raise ValueError('parquet_read 缺少文件路径参数 path')
    return _utils.duckdb_query('SELECT * FROM read_parquet(%s)' % _utils.quote_str(path))


def excel_read(ctx, upstream, path='', sheet_name='0', **params):
    if not path:
        raise ValueError('excel_read 缺少文件路径参数 path')
    sheet = int(sheet_name) if str(sheet_name).strip().isdigit() else sheet_name
    return pd.read_excel(path, sheet_name=sheet, engine='openpyxl')


def _sqlalchemy_query(url, sql):
    if not sql:
        raise ValueError('数据库查询缺少 sql 参数')
    import sqlalchemy
    engine = sqlalchemy.create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            return pd.read_sql(sqlalchemy.text(sql), conn)
    finally:
        engine.dispose()


def _db_url(driver, host, port, user, password, database):
    if not host:
        raise ValueError('数据库查询缺少 host 参数')
    if not user:
        raise ValueError('数据库查询缺少 user 参数')
    if not database:
        raise ValueError('数据库查询缺少 database 参数')
    from urllib.parse import quote_plus
    return '%s://%s:%s@%s:%s/%s' % (
        driver, quote_plus(str(user)), quote_plus(str(password or '')),
        host, port, database)


def mysql_query(ctx, upstream, host='', port='3306', user='', password='', database='', sql='', **params):
    url = _db_url('mysql+pymysql', host, port, user, password, database)
    return _sqlalchemy_query(url, sql)


def postgres_query(ctx, upstream, host='', port='5432', user='', password='', database='', sql='', **params):
    url = _db_url('postgresql+psycopg2', host, port, user, password, database)
    return _sqlalchemy_query(url, sql)


def hive_query(ctx, upstream, host='', port='10000', username='', database='default', sql='', **params):
    if not host:
        raise ValueError('hive_query 缺少 host 参数')
    if not sql:
        raise ValueError('hive_query 缺少 sql 参数')
    from pyhive import hive
    conn = hive.Connection(host=host, port=int(port), username=username or None, database=database or None)
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall()
        columns = [str(desc[0]).split('.')[-1] for desc in (cursor.description or [])]
        return pd.DataFrame(rows, columns=columns)
    finally:
        conn.close()


def _json_to_df(payload):
    if isinstance(payload, list):
        return pd.DataFrame(payload)
    if isinstance(payload, dict):
        return pd.DataFrame([payload])
    raise ValueError('HTTP 接口返回不是表格结构（需为对象数组或对象）: %s' % type(payload).__name__)


def http_api_fetch(ctx, upstream, url='', method='GET', headers='{}', params='{}',
                   body='', timeout='30', data_path='', **kw):
    if not url:
        raise ValueError('http_api_fetch 缺少 url 参数')
    import requests
    method = (method or 'GET').upper()
    if method not in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE'):
        raise ValueError('http_api_fetch 不支持的 method: %s' % method)
    headers_obj = _utils.parse_json(headers, {}, 'headers')
    params_obj = _utils.parse_json(params, {}, 'params')
    body_obj = _utils.parse_json(body, None, 'body') if body else None
    response = requests.request(
        method, url, headers=headers_obj, params=params_obj,
        json=body_obj if body_obj is not None else None,
        timeout=float(timeout),
    )
    response.raise_for_status()
    payload = response.json()
    if data_path:
        current = payload
        for part in str(data_path).split('.'):
            if isinstance(current, list):
                current = current[int(part)]
            else:
                current = current[part]
        payload = current
    return _json_to_df(payload)
