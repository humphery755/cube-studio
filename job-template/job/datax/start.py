#!/usr/bin/env python
"""datax 导出算子入口：参数化渲染 DataX job json 后执行导出。

渲染契约见 tests/test_render.py：模板 to-csv.json 的占位符经结构化改写注入
（json loads/dumps，保证产物是合法 DataX job json——旧实现 str.replace 会产生
单引号非法 JSON、query_sql 未接线、utf8 后缀误拼所有引擎，均已修复）。
"""
import argparse
import json
import os
import shutil
from subprocess import PIPE, STDOUT, Popen


def exe_command(command):
    """执行 shell 命令并实时打印输出"""
    print(command)
    process = Popen(command, stdout=PIPE, stderr=STDOUT, shell=True)
    with process.stdout:
        for line in iter(process.stdout.readline, b''):
            print(line.decode().strip(), flush=True)
    exitcode = process.wait()
    return exitcode


def render_job_config(db_type, host, database, table, columns, query_sql,
                      username, password, save_path):
    """读 to-csv.json 模板渲染 DataX job json，返回合法 JSON 字符串。

    query_sql 提供时走 querySql 模式（reader 去掉 table/column，DataX 关系型
    reader 的 querySql 与 column 互斥）；否则 table+column 模式；两者都缺为
    配置错误。jdbcUrl 的 utf8 后缀仅 mysql 拼接（MySQL 方言专用）。
    """
    if not query_sql and not table:
        raise ValueError('query_sql 与 table 必须提供其一（导出表名或查询语句）')
    template_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'to-csv.json')
    with open(template_path) as f:
        job = json.load(f)
    content = job['job']['content'][0]
    reader, writer = content['reader'], content['writer']
    reader['name'] = '%sreader' % db_type
    parameter = reader['parameter']
    parameter['username'] = username
    parameter['password'] = password
    database_part = database
    if db_type == 'mysql':
        database_part = '%s?useUnicode=true&characterEncoding=utf8' % database
    parameter['connection'][0]['jdbcUrl'] = 'jdbc:%s://%s/%s' % (db_type, host, database_part)
    if query_sql:
        parameter['querySql'] = query_sql
        parameter.pop('column', None)
        parameter['connection'][0].pop('table', None)
    else:
        parameter['column'] = list(columns)
        parameter['connection'][0]['table'] = [table]
    writer['parameter']['path'] = os.path.dirname(save_path)
    writer['parameter']['fileName'] = os.path.basename(save_path)
    writer['parameter']['header'] = list(columns)
    return json.dumps(job, ensure_ascii=False, indent=4)


if __name__ == '__main__':
    arg_parser = argparse.ArgumentParser('数据导入')
    arg_parser.add_argument('--db_type', type=str, help="数据库类型", default='')
    arg_parser.add_argument('--host', type=str, help="地址", default='')
    arg_parser.add_argument('--database', type=str, help="数据库", default='')
    arg_parser.add_argument('--table', type=str, help="表名", default='')
    arg_parser.add_argument('--columns', type=str, help="字段名", default='')
    arg_parser.add_argument('--query_sql', type=str, help="查询语句", default='')
    arg_parser.add_argument('--username', type=str, help="用户名", default='')
    arg_parser.add_argument('--password', type=str, help="密码", default='')
    arg_parser.add_argument('--save_path', type=str, help="保存地址", default='')

    args = arg_parser.parse_args()
    columns = [x.strip() for x in args.columns.split(',') if x.strip()]
    outdir = os.path.dirname(args.save_path)
    outname = os.path.basename(args.save_path)

    config = render_job_config(args.db_type, args.host, args.database, args.table,
                               columns, args.query_sql, args.username, args.password,
                               args.save_path)
    config_file = args.db_type + '_csv.json'
    with open(config_file, mode='w') as f:
        f.write(config)

    command = 'python datax.py %s' % config_file
    exitcode = exe_command(command)
    if exitcode:
        exit(exitcode)
    # 将导出文件的随机数后缀去掉，归位到 save_path
    for file in os.listdir(outdir):
        if outname in file:
            if os.path.exists(args.save_path):
                os.remove(args.save_path)
            shutil.move(os.path.join(outdir, file), args.save_path)
