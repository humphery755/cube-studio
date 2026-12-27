"""sqllab 查询执行：校验引擎与连接串方言后真实执行，任何失败原样上抛。

历史缺陷：handle_task 只对 mysql/postgres 执行，其他已注册引擎不执行却把任务标 success（假成功）。
本模块是所有引擎的统一执行入口。
"""
import pandas as pd
from sqlalchemy import create_engine, text

# 引擎标签 → SQLAlchemy 方言名。只注册平台有驱动的引擎；未在此表的引擎一律拒绝执行。
# dm 需达梦官方驱动 dmPython + sqlalchemy-dm（按需安装，见 install/docker/requirements.txt 注释）；
# gauss 复用 postgresql 方言（GaussDB 兼容 PG 协议）。两引擎暂无真实测试库（环境受限档），
# 远程终止走「暂不支持」降级文案，待有环境再补 kill 语义。
SUPPORTED_ENGINES = {
    'mysql': 'mysql',
    'postgres': 'postgresql',
    'clickhouse': 'clickhouse',
    'hive': 'hive',
    'presto': 'presto',
    'impala': 'impala',
    'dm': 'dm',
    'gauss': 'postgresql',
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


def _ch_like_escape(value):
    """ClickHouse LIKE 模式转义：反斜杠与通配符（% _）转义 + 单引号双写。

    不转义会让 % 扩大命中面（误杀同用户其他查询），尾随 \ 会吃掉拼接的
    % 通配符导致零匹配——而 KILL QUERY WHERE 零命中不报错，构成假成功。
    """
    value = value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return value.replace("'", "''")


def kill_query(engine_label, engine_uri, task_ctx):
    """终止引擎侧查询。

    task_ctx: {'ident': dict|None, 'qsql': str, 'username': str, 'start_time': str}。
    mysql 经 KILL QUERY <conn_id>、postgres 经 pg_cancel_backend(<pid>)（ident 从
    task_ctx['ident'] 取，缺标识抛 RuntimeError）；clickhouse 经文本匹配
    KILL QUERY WHERE user=... AND query LIKE ... AND query_start_time > ...（无需
    ident；qsql 按 LIKE 模式转义、username 等值只双写单引号；零命中返回明确
    err_msg 而非假成功）。成功返回 {'err_msg': '', 'kill_sql': <语句>}；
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
        with create_engine(engine_uri).connect() as conn:
            conn.execute(text(kill_sql))
        return {'err_msg': '', 'kill_sql': kill_sql}
    if engine_label == 'clickhouse':
        username = task_ctx.get('username', '').replace("'", "''")
        kill_sql = "KILL QUERY WHERE user='%s' AND query LIKE '%s%%' AND query_start_time > '%s'" % (
            username, _ch_like_escape(task_ctx.get('qsql', '')), task_ctx.get('start_time', ''))
        with create_engine(engine_uri).connect() as conn:
            result = conn.execute(text(kill_sql))
        killed = result.scalar()
        if killed == 0:
            # KILL QUERY WHERE 零命中本身不报错，必须显式暴露否则是假成功
            return {'err_msg': '未匹配到运行中的查询，任务可能已结束（kill 零命中）'}
        return {'err_msg': '', 'kill_sql': kill_sql}
    # hive/presto/impala：业务降级（预期内的能力边界，非系统错误、非假成功）
    return {'err_msg': '该引擎暂不支持远程终止'}
