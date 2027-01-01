"""ETL 外部调度模板运行入口（workflow=etl）：python /app/etl_runner.py /etc/dag/dag.json

平台侧仅负责编排与 K8s Job 提交；本入口对可在容器内执行的模板（shell / SQL / 绑定透传）
直接执行，对依赖外部大数据组件（hdfs/hive/cos/spark）的模板显式报错（不静默成功）。
"""
import os
import subprocess
import sys
import traceback

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from ctx import Context  # noqa: E402
from runner import load_json, topological_order  # noqa: E402

_TEMPLATE_ALIAS = {
    '已存在任务': 'bind_task',
    'xx平台任务流': 'bind_pipeline',
    'hdfs入库至hive': 'hdfs_to_hive',
    'hive出库至hdfs': 'hive_to_hdfs',
    'hdfs导入cos': 'hdfs_to_cos',
    'cos导入hdfs': 'cos_to_hdfs',
    'SparkScala': 'spark_scala',
    'SQL': 'sql',
    'pyspark': 'pyspark',
    'shell': 'shell',
}
_EXTERNAL_ONLY = ('hdfs_to_hive', 'hive_to_hdfs', 'hdfs_to_cos', 'cos_to_hdfs',
                  'spark_scala', 'pyspark')


def _run_node(ctx, node, task_id):
    template = _TEMPLATE_ALIAS.get(node.get('template') or '', node.get('template') or '')
    params = ctx.render(node.get('task-config') or {})
    if template in ('bind_task', 'bind_pipeline'):
        return {'bound': True, 'template': template,
                'target': params.get('etl_task_id') or params.get('pipeline_id', '')}
    if template == 'shell':
        command = params.get('command') or ''
        if not command.strip():
            raise ValueError('shell 节点缺少 command 参数')
        subprocess.run(command, shell=True, executable='/bin/bash', check=True)
        return {'command': command}
    if template == 'sql':
        sql = params.get('filterSQL') or params.get('sql') or ''
        if not sql.strip():
            raise ValueError('SQL 节点缺少 filterSQL 参数')
        from operators import _utils
        con = _utils.duckdb_connect()
        try:
            con.execute(sql)
        finally:
            con.close()
        return {'sql_executed': True}
    if template in _EXTERNAL_ONLY:
        raise RuntimeError('模板 %s 依赖外部大数据组件（HDFS/Hive/COS/Spark），'
                           '当前运行镜像未内置对应客户端，请改用外部调度系统执行' % template)
    raise ValueError('未知 ETL 模板: %s' % template)


def run_etl_dag(dag, ctx):
    order = topological_order(dag)
    results = {}
    for name in order:
        node = dag[name]
        task_id = str(node.get('task_id') or name)
        ctx.log(task_id, '开始执行 ETL 节点 %s（模板 %s）' % (name, node.get('template')))
        try:
            results[name] = _run_node(ctx, node, task_id)
        except Exception:
            ctx.log(task_id, traceback.format_exc())
            raise
        ctx.write_preview(task_id, results[name])
        ctx.log(task_id, '执行成功')
    return results


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print('用法: python etl_runner.py <dag.json>', file=sys.stderr)
        return 2
    try:
        dag = load_json(argv[0])
        env = os.environ
        ctx = Context(
            pipeline_id=env.get('PIPELINE_ID', ''),
            pipeline_name=env.get('PIPELINE_NAME', ''),
            run_id=env.get('RUN_ID', ''),
            creator=env.get('CREATOR', ''),
            project_name=env.get('PROJECT_NAME', ''),
            now_ts=env.get('NOW_TS') or None,
        )
        run_etl_dag(dag, ctx)
    except Exception as exc:
        print('运行失败: %s' % exc, file=sys.stderr)
        traceback.print_exc()
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
