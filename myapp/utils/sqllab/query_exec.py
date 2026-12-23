"""sqllab 查询执行：校验引擎与连接串方言后真实执行，任何失败原样上抛。

历史缺陷：handle_task 只对 mysql/postgres 执行，其他已注册引擎不执行却把任务标 success（假成功）。
本模块是所有引擎的统一执行入口。
"""
import pandas as pd
from sqlalchemy import create_engine, text

# 引擎标签 → SQLAlchemy 方言名。只注册平台有驱动的引擎；未在此表的引擎一律拒绝执行。
SUPPORTED_ENGINES = {
    'mysql': 'mysql',
    'postgres': 'postgresql',
    'clickhouse': 'clickhouse',
    'hive': 'hive',
    'presto': 'presto',
    'impala': 'impala',
}


def execute_query(engine_arg1, engine_uri, sql):
    """校验引擎标签与连接串方言一致后执行查询，返回 DataFrame

    未知引擎抛 RuntimeError；方言不匹配抛 RuntimeError；连接/语法错误原样上抛。
    """
    expected_dialect = SUPPORTED_ENGINES.get(engine_arg1)
    if not expected_dialect:
        raise RuntimeError('引擎未实现: %s（支持 %s）' % (engine_arg1, ','.join(sorted(SUPPORTED_ENGINES))))
    engine = create_engine(engine_uri)
    if engine.dialect.name != expected_dialect:
        raise RuntimeError('引擎 %s 与连接串方言 %s 不匹配，请检查引擎选择与连接串' % (
            engine_arg1, engine.dialect.name))
    return pd.read_sql_query(sql, engine)


# mysql/pg 在执行连接上先取引擎侧标识（CONNECTION_ID / pg_backend_pid），
# clickhouse 无标识需求——远程终止走文本匹配 kill（见 kill_query）
_IDENT_QUERIES = {
    'mysql': ("SELECT CONNECTION_ID()", 'mysql_conn_id'),
    'postgres': ("SELECT pg_backend_pid()", 'pg_pid'),
}


def run_query_with_ident(engine_label, engine_uri, sql, on_ident=None):
    """单连接执行查询；mysql/pg 在查询开始前经 on_ident 上报引擎侧连接标识。

    标识只在查询自己的连接建立后才可知，返回后再落库对远程终止无用，
    故经回调前移持久化；on_ident 为 None 时安全跳过。返回 DataFrame。
    """
    expected_dialect = SUPPORTED_ENGINES.get(engine_label)
    if not expected_dialect:
        raise RuntimeError('引擎未实现: %s（支持 %s）' % (engine_label, ','.join(sorted(SUPPORTED_ENGINES))))
    engine = create_engine(engine_uri)
    if engine.dialect.name != expected_dialect:
        raise RuntimeError('引擎 %s 与连接串方言 %s 不匹配，请检查引擎选择与连接串' % (
            engine_label, engine.dialect.name))
    with engine.connect() as conn:
        ident_query = _IDENT_QUERIES.get(engine_label)
        if ident_query and on_ident:
            sql_text, ident_type = ident_query
            ident_value = conn.execute(text(sql_text)).scalar()
            on_ident({'engine': engine_label, 'type': ident_type, 'value': ident_value})
        return pd.read_sql_query(sql, conn)


def kill_query(engine_label, engine_uri, task_ctx):
    """终止引擎侧查询。

    task_ctx: {'ident': dict|None, 'qsql': str, 'username': str, 'start_time': str}。
    mysql 经 KILL QUERY <conn_id>、postgres 经 pg_cancel_backend(<pid>)（ident 从
    task_ctx['ident'] 取，缺标识抛 RuntimeError）；clickhouse 经文本匹配
    KILL QUERY WHERE user=... AND query LIKE ... AND query_start_time > ...（无需
    ident，qsql 单引号双写转义）。成功返回 {'err_msg': '', 'kill_sql': <语句>}；
    hive/presto/impala 为业务降级，返回明确文案；未知引擎抛 RuntimeError。
    """
    if engine_label not in SUPPORTED_ENGINES:
        raise RuntimeError('引擎未实现: %s（支持 %s）' % (engine_label, ','.join(sorted(SUPPORTED_ENGINES))))
    ident = (task_ctx or {}).get('ident')
    if engine_label in ('mysql', 'postgres'):
        if not ident or 'value' not in ident:
            raise RuntimeError('该任务无引擎侧查询标识，无法终止（mysql/pg 需执行期上报的连接标识）')
        kill_sql = ('KILL QUERY %s' % ident['value'] if engine_label == 'mysql'
                    else 'SELECT pg_cancel_backend(%s)' % ident['value'])
    elif engine_label == 'clickhouse':
        qsql = task_ctx.get('qsql', '').replace("'", "''")
        kill_sql = "KILL QUERY WHERE user='%s' AND query LIKE '%s%%' AND query_start_time > '%s'" % (
            task_ctx.get('username', ''), qsql, task_ctx.get('start_time', ''))
    else:
        # hive/presto/impala：业务降级（预期内的能力边界，非系统错误、非假成功）
        return {'err_msg': '该引擎暂不支持远程终止'}
    with create_engine(engine_uri).connect() as conn:
        conn.execute(text(kill_sql))
    return {'err_msg': '', 'kill_sql': kill_sql}
