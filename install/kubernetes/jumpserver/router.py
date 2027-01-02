#!/usr/bin/env python3
"""notebook SSH 跳板路由层（04-管理.md G4-9）。

单端口跳板：客户端以 `<notebook名>-<owner>` 登录跳板机，本模块按登录用户名查 notebook 表，
校验归属后转发至该 notebook 的 SSH_PORT 集群内 Service（`<name>-external.<ns>.svc.cluster.local`）。
非本仓 notebook、非本人归属、notebook 不存在/未运行一律显式拒绝并记日志。

子命令：
- route    <username>  解析并打印转发目标 host:port（供 sshd ForceCommand/调试）
- forward  <username>  解析后 exec nc 建立端到端 SSH 隧道（sshd ForceCommand 入口）
- sync-users           按 notebook 表批量创建跳板机 OS 账号（useradd，ForceCommand 依赖账号存在）

仅依赖标准库 + pymysql（DB 查询），不导入 myapp 应用本体；纯函数（parse_username/resolve_route/
compute_ssh_port）可脱离 DB 单测（见 myapp/tests/views/test_jumpserver_router.py）。
"""
import argparse
import ast
import json
import logging
import os
import re
import sys

logging.basicConfig(level=logging.INFO, format='%(asctime)s: %(levelname)s: %(message)s')
logger = logging.getLogger('jumpserver')

# 与 notebook 命名规则一致：小写字母开头，小写字母/数字/-组成，不以 - 开头结尾
_USERNAME_RE = re.compile(r'^[a-z][a-z0-9\-]*[a-z0-9]$')


class JumpDenied(Exception):
    """路由拒绝（用户名不合法/notebook 不存在或已删除/非本人归属/未运行）。"""
    pass


def parse_username(username):
    """解析 `<notebook名>-<owner>`；notebook 名本身可含 -，owner 取最后一段。

    非法（无 - / 字符集不符）返回 None。
    """
    username = str(username or '').strip()
    if '-' not in username or not _USERNAME_RE.match(username):
        return None
    notebook_name, owner = username.rsplit('-', 1)
    if not notebook_name or not owner:
        return None
    return notebook_name, owner


def _eval_port_expr(port_expr, notebook_id):
    """安全求值端口表达式（如 '10000+10*ID'）：ID 代入 notebook_id，仅允许整数与 + - * // % 运算。"""
    expr = str(port_expr).replace('ID', str(int(notebook_id)))
    try:
        node = ast.parse(expr, mode='eval').body
    except SyntaxError as exc:
        raise ValueError('非法端口表达式: %r (%s)' % (port_expr, exc))

    def _eval(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, int) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            val = _eval(n.operand)
            return val if isinstance(n.op, ast.UAdd) else -val
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod)):
            left, right = _eval(n.left), _eval(n.right)
            if isinstance(n.op, ast.Add):
                return left + right
            if isinstance(n.op, ast.Sub):
                return left - right
            if isinstance(n.op, ast.Mult):
                return left * right
            if right == 0:
                raise ValueError('端口表达式除零: %r' % port_expr)
            return left // right if isinstance(n.op, ast.FloorDiv) else left % right
        raise ValueError('非法端口表达式: %r（仅允许整数与 + - * // %% 运算）' % port_expr)

    return _eval(node)


def compute_ssh_port(notebook_id, port_expr=None, black_ports=None):
    """notebook SSH_PORT 计算，与 myapp.utils.core.get_not_black_port 同口径：
    NOTEBOOK_PORT 表达式（ID 代换）求值后顺延跳过黑名单端口，取第 2 个（+0 是 jupyterlab，+1 是 sshd）。"""
    port_expr = port_expr if port_expr is not None else os.environ.get('NOTEBOOK_PORT', '10000+10*ID')
    black_ports = set(black_ports if black_ports is not None else
                      [int(x) for x in os.environ.get('BLACK_PORT', '10250').split(',') if x.strip()])
    base = _eval_port_expr(port_expr, notebook_id)
    meet_port = []
    port = base
    while len(meet_port) < 5:
        if port not in black_ports:
            meet_port.append(port)
        port += 1
    return meet_port[1]


def resolve_route(username, notebook, port_expr=None, black_ports=None):
    """按登录用户名校验归属并返回转发目标 (host, port)。

    notebook: 查询行（dict 或带属性对象，字段 name/id/namespace/expand/created_by.username），
    不存在传 None。拒绝一律抛 JumpDenied（含明确原因，调用方记日志）。
    """
    parsed = parse_username(username)
    if not parsed:
        raise JumpDenied('登录用户名 %r 不合法，须形如 <notebook名>-<owner>' % username)
    notebook_name, owner = parsed

    if notebook is None:
        raise JumpDenied('notebook %s 不存在或已删除' % notebook_name)
    row_name = notebook.get('name') if isinstance(notebook, dict) else notebook.name
    if row_name != notebook_name:
        raise JumpDenied('notebook %s 不存在或已删除' % notebook_name)

    row_user = (notebook.get('username') if isinstance(notebook, dict)
                else getattr(notebook.created_by, 'username', None) if notebook.created_by else None)
    if not row_user or row_user != owner:
        raise JumpDenied('notebook %s 非用户 %s 本人归属，拒绝' % (notebook_name, owner))

    expand = notebook.get('expand') if isinstance(notebook, dict) else notebook.expand
    status = ''
    try:
        status = (json.loads(expand) if expand else {}).get('status', 'online')
    except ValueError:
        status = 'online'
    if status == 'offline':
        raise JumpDenied('notebook %s 未运行（offline），请先在平台 reset 启动' % notebook_name)

    row_id = notebook.get('id') if isinstance(notebook, dict) else notebook.id
    row_ns = notebook.get('namespace') if isinstance(notebook, dict) else notebook.namespace
    port = compute_ssh_port(row_id, port_expr=port_expr, black_ports=black_ports)
    host = '%s-external.%s.svc.cluster.local' % (notebook_name, row_ns)
    return host, port


def lookup_notebook(notebook_name):
    """按名称查 notebook 行（dict：name/id/namespace/expand/username）。连接失败按系统错误上抛。"""
    import pymysql
    conn = pymysql.connect(
        host=os.environ['JUMPSERVER_DB_HOST'],
        port=int(os.environ.get('JUMPSERVER_DB_PORT', '3306')),
        user=os.environ['JUMPSERVER_DB_USER'],
        password=os.environ['JUMPSERVER_DB_PASSWD'],
        database=os.environ['JUMPSERVER_DB_NAME'],
        charset='utf8mb4',
    )
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                'SELECT n.name, n.id, n.namespace, n.expand, u.username '
                'FROM notebook n LEFT JOIN ab_user u ON n.created_by_fk = u.id '
                'WHERE n.name = %s LIMIT 1', (notebook_name,))
            return cursor.fetchone()
    finally:
        conn.close()


def deny_and_log(username, reason):
    logger.warning('跳板拒绝 username=%s: %s', username, reason)
    print(reason, file=sys.stderr)
    sys.exit(1)


def cmd_forward(username):
    """sshd ForceCommand 入口：校验归属后 exec nc 建立到 notebook sshd 的端到端隧道。"""
    parsed = parse_username(username)
    notebook_name = parsed[0] if parsed else '?'
    try:
        notebook = lookup_notebook(notebook_name)
        host, port = resolve_route(username, notebook)
    except JumpDenied as e:
        deny_and_log(username, str(e))
    logger.info('跳板转发 username=%s -> %s:%s', username, host, port)
    os.execvp('nc', ['nc', '-w', '300', host, str(port)])


def cmd_sync_users():
    """按 notebook 表创建跳板机 OS 账号（<notebook>-<owner>），供 sshd 按客户端用户名匹配登录。
    幂等：已存在的账号跳过。"""
    import pymysql
    import subprocess
    conn = pymysql.connect(
        host=os.environ['JUMPSERVER_DB_HOST'],
        port=int(os.environ.get('JUMPSERVER_DB_PORT', '3306')),
        user=os.environ['JUMPSERVER_DB_USER'],
        password=os.environ['JUMPSERVER_DB_PASSWD'],
        database=os.environ['JUMPSERVER_DB_NAME'],
        charset='utf8mb4',
    )
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                'SELECT n.name, u.username FROM notebook n '
                'LEFT JOIN ab_user u ON n.created_by_fk = u.id WHERE u.username IS NOT NULL')
            rows = cursor.fetchall()
    finally:
        conn.close()
    password = os.environ.get('JUMPSERVER_PASSWORD', '')
    created = 0
    for row in rows:
        login = '%s-%s' % (row['name'], row['username'])
        probe = subprocess.run(['id', login], capture_output=True)
        if probe.returncode == 0:
            continue
        subprocess.run(['useradd', '-M', '-s', '/bin/bash', login], check=True)
        subprocess.run(['chpasswd'], input='%s:%s\n' % (login, password),
                       text=True, capture_output=True, check=True)
        created += 1
    logger.info('跳板账号同步完成，新建 %s 个', created)


def main():
    parser = argparse.ArgumentParser(description='notebook SSH 跳板路由层')
    parser.add_argument('command', choices=['route', 'forward', 'sync-users'])
    parser.add_argument('username', nargs='?', default='', help='登录用户名 <notebook名>-<owner>')
    args = parser.parse_args()
    if args.command == 'sync-users':
        cmd_sync_users()
        return
    if not args.username:
        parser.error('route/forward 需要 <username> 参数')
    if args.command == 'route':
        try:
            notebook = lookup_notebook(parse_username(args.username)[0])
            host, port = resolve_route(args.username, notebook)
        except JumpDenied as e:
            deny_and_log(args.username, str(e))
        print('%s:%s' % (host, port))
        return
    cmd_forward(args.username)


if __name__ == '__main__':
    main()