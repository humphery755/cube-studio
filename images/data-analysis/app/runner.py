"""数据分析任务流运行入口：读取 /etc/dag/dag.json，按拓扑序顺序执行算子并写预览/日志。

启动命令：python /app/runner.py /etc/dag/dag.json
环境变量：PIPELINE_ID / PIPELINE_NAME / RUN_ID / CREATOR / PROJECT_NAME / NOW_TS
（PIPELINE_RESULTS_ROOT 可选，仅用于本地测试覆盖 /pipeline_results）。
未注册算子或任意节点失败显式报错并以退出码 1 结束。
"""
import json
import os
import sys
import traceback

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from ctx import Context  # noqa: E402
from operators import get_operator  # noqa: E402


def load_json(path):
    with open(path, encoding='utf-8') as handle:
        try:
            return json.load(handle)
        except ValueError as exc:
            raise ValueError('JSON 解析失败 %s: %s' % (path, exc))


def topological_order(dag):
    if not isinstance(dag, dict) or not dag:
        raise ValueError('dag.json 为空或不是对象结构')
    deps = {}
    for name, node in dag.items():
        if not isinstance(node, dict):
            raise ValueError('节点 %s 结构不是对象' % name)
        upstream = node.get('upstream') or []
        if not isinstance(upstream, list):
            raise ValueError('节点 %s 的 upstream 不是数组' % name)
        missing = [item for item in upstream if item not in dag]
        if missing:
            raise ValueError('节点 %s 的上游不存在: %s' % (name, ','.join(missing)))
        deps[name] = list(upstream)
    ordered = []
    resolved = set()
    while len(ordered) < len(dag):
        ready = [name for name in dag
                 if name not in resolved and all(item in resolved for item in deps[name])]
        if not ready:
            remaining = [name for name in dag if name not in resolved]
            raise ValueError('DAG 存在循环依赖: %s' % ','.join(remaining))
        for name in ready:
            ordered.append(name)
            resolved.add(name)
    return ordered


def run_dag(dag, ctx):
    order = topological_order(dag)
    statuses = {name: 'pending' for name in dag}
    ctx.write_progress(statuses)
    results = {}
    for name in order:
        node = dag[name]
        template = node.get('template') or ''
        task_id = str(node.get('task_id') or name)
        params = node.get('task-config') or {}
        if not isinstance(params, dict):
            raise ValueError('节点 %s 的 task-config 不是对象' % name)
        statuses[name] = 'running'
        ctx.write_progress(statuses)
        ctx.log(task_id, '开始执行算子 %s（模板 %s）' % (name, template))
        try:
            if not template:
                raise ValueError('节点 %s 缺少 template 字段' % name)
            operator = get_operator(template)
            upstream = {item: results[item] for item in (node.get('upstream') or [])}
            result = operator(ctx, upstream, **ctx.render(params))
        except Exception:
            statuses[name] = 'failed'
            ctx.write_progress(statuses)
            ctx.log(task_id, traceback.format_exc())
            raise
        results[name] = result
        ctx.write_preview(task_id, result)
        statuses[name] = 'success'
        ctx.write_progress(statuses)
        ctx.log(task_id, '执行成功')
    return results


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print('用法: python runner.py <dag.json>', file=sys.stderr)
        return 2
    dag_path = argv[0]
    try:
        dag = load_json(dag_path)
        config_path = os.path.join(os.path.dirname(os.path.abspath(dag_path)), 'pipeline_config.json')
        pipeline_config = load_json(config_path) if os.path.exists(config_path) else {}
        env = os.environ
        ctx = Context(
            pipeline_id=env.get('PIPELINE_ID', ''),
            pipeline_name=env.get('PIPELINE_NAME', ''),
            run_id=env.get('RUN_ID', ''),
            creator=env.get('CREATOR', ''),
            project_name=env.get('PROJECT_NAME', ''),
            now_ts=env.get('NOW_TS') or None,
            pipeline_config=pipeline_config,
        )
        run_dag(dag, ctx)
    except Exception as exc:
        print('运行失败: %s' % exc, file=sys.stderr)
        traceback.print_exc()
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
