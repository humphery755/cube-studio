# -*- coding: utf-8 -*-
"""hyperparameter-search-ray 算子（S3）：Ray Tune + ASHA 驱动外部训练命令多轮搜索。

trial：拼 `cd {workdir} && {command}` + 逐超参 `--{key} {value}` → 执行 → outfile 校验 →
复制 `_<params>.json` 副本区分各 trial → 读指标 tune.report。
产出：result_save_path CSV + <名>_best.json + /metric.json（echart-parallel，平台 S7 渲染）。
"""
import argparse
import json
import math
import os
import random
import shlex
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace


# 搜索空间允许的 tune 采样构造函数白名单（固定集合，不开放 tune 任意可调用对象）
TUNE_CONSTRUCTORS = {'grid_search', 'choice', 'uniform', 'loguniform', 'randint', 'randn',
                     'quniform', 'qloguniform', 'qrandint', 'sample_from'}


def _eval_search_node(node, tune):
    """AST 白名单求值：仅字面量/容器/tune.<fn>(...) 调用——零 eval、零任意代码执行面。"""
    import ast
    if isinstance(node, ast.Expression):
        return _eval_search_node(node.body, tune)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Dict):
        return {_eval_search_node(k, tune): _eval_search_node(v, tune)
                for k, v in zip(node.keys, node.values)}
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval_search_node(e, tune) for e in node.elts]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval_search_node(node.operand, tune)
        return -value if isinstance(node.op, ast.USub) else +value
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'tune':
        if node.attr not in TUNE_CONSTRUCTORS:
            raise ValueError('搜索空间仅允许 tune 采样构造函数 %s，当前: %s'
                             % (sorted(TUNE_CONSTRUCTORS), node.attr))
        fn = getattr(tune, node.attr)
        if not callable(fn):
            raise ValueError('tune 无可用采样函数: %s' % node.attr)
        return fn
    if isinstance(node, ast.Call):
        fn = _eval_search_node(node.func, tune)
        args = [_eval_search_node(a, tune) for a in node.args]
        kwargs = {kw.arg: _eval_search_node(kw.value, tune) for kw in node.keywords}
        return fn(*args, **kwargs)
    raise ValueError('搜索空间含不支持的表达式: %s' % type(node).__name__)


def parse_params(raw, tune):
    """--params 搜索空间字符串 → dict（AST 白名单解析 tune.grid_search/choice/uniform 等）。

    不使用 eval：平台用户可控字符串零代码执行面。解析失败显式报错。
    """
    import ast
    if not raw or not raw.strip():
        return {}
    try:
        tree = ast.parse(raw.strip(), mode='eval')
        space = _eval_search_node(tree, tune)
    except Exception as e:
        raise ValueError('--params 解析失败（期望 tune.grid_search/choice/uniform 等字典字符串）: %s' % e)
    if not isinstance(space, dict):
        raise ValueError('--params 必须是搜索空间字典')
    return space


def _sanitize(obj):
    """递归把非有限数值（nan/inf）转 None——json.dump 默认会写 NaN/Infinity，前端 JSON.parse 拒收。"""
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


def build_trial_argv(command, config):
    """训练命令 argv（shlex.split）+ 本 trial 采样到的每个超参逐个追加为 --key value。

    shell=False 执行：命令须为纯 argv 形态（不含 &&/管道等 shell 语法），零注入面。
    """
    argv = shlex.split(command)
    if not argv:
        raise ValueError('--command 为空')
    for key, value in config.items():
        argv += ['--%s' % key, str(value)]
    return argv


def run_trial(config, ctx):
    """执行单 trial：命令 → outfile 校验 → 副本区分 → 指标上报。"""
    argv = build_trial_argv(ctx.command, config)
    time.sleep(random.randint(1, 100) / 100.0)  # 错开多 trial 并发写同一 outfile
    result = subprocess.run(argv, cwd=ctx.workdir, shell=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError('trial 命令失败（退出码 %s）: %s'
                           % (result.returncode, (result.stderr or result.stdout)[-500:]))
    outfile = ctx.outfile if os.path.isabs(ctx.outfile) else os.path.join(ctx.workdir, ctx.outfile)
    if not os.path.exists(outfile):
        raise RuntimeError('trial 未产出 outfile: %s' % outfile)

    params_tag = json.dumps(config, ensure_ascii=False, sort_keys=True, default=str)
    stem = outfile[:-len('.json')] if outfile.endswith('.json') else outfile
    shutil.copyfile(outfile, '%s_%s.json' % (stem, params_tag))

    with open(outfile, encoding='utf-8') as f:
        result_json = json.load(f)
    if ctx.metric not in result_json:
        raise RuntimeError('outfile 缺指标键 %s: %s' % (ctx.metric, outfile))
    ctx.tune.report({ctx.metric: result_json[ctx.metric]})


def write_outputs(analysis, ctx):
    """三件产出：CSV（config/* 列 + metric 列）、<名>_best.json、/metric.json。"""
    df = analysis.results_df
    if df is None or df.empty:
        raise ValueError('Ray Tune 无结果（results_df 为空），不产出空 CSV')
    df.to_csv(ctx.result_save_path, index=False)

    if df[ctx.metric].isna().all():
        raise ValueError('metric 列全为 NaN，无有效结果可选最佳')
    best_row = df.loc[df[ctx.metric].idxmax()] if ctx.mode == 'max' else df.loc[df[ctx.metric].idxmin()]
    best = {
        'config': {c[len('config/'):]: best_row[c] for c in df.columns if c.startswith('config/')},
        ctx.metric: best_row[ctx.metric],
    }
    stem = (ctx.result_save_path[:-len('.csv')] if ctx.result_save_path.endswith('.csv')
            else ctx.result_save_path)
    best_path = '%s_best.json' % stem
    with open(best_path, 'w', encoding='utf-8') as f:
        json.dump(_sanitize(best), f, ensure_ascii=False, indent=2, default=str, allow_nan=False)

    option = {
        'metric_type': 'echart-parallel',
        'file_path': ctx.result_save_path,
        'parallelAxis': [{'dim': i, 'name': c} for i, c in enumerate(df.columns)],
        'series': [{'type': 'parallel', 'data': df.values.tolist()}],
    }
    with open(ctx.metric_path, 'w', encoding='utf-8') as f:
        json.dump(_sanitize(option), f, ensure_ascii=False, indent=2, default=str, allow_nan=False)
    return best_path


def main(argv=None):
    parser = argparse.ArgumentParser(description='hyperparameter-search-ray')
    parser.add_argument('--workdir', default='', help='命令执行目录（相对 outfile/result_save_path 基于它解析）')
    parser.add_argument('--command', default='', help='训练命令；其后追加各超参 --key value')
    parser.add_argument('--params', default='', help='Ray Tune 搜索空间字典字符串（tune.grid_search/choice/uniform）')
    parser.add_argument('--outfile', required=True, help='训练脚本写出的评估结果 JSON 路径')
    parser.add_argument('--metric', default='', help='评估指标名（在 outfile JSON 中读该 key）')
    parser.add_argument('--mode', default='max', choices=['max', 'min'])
    parser.add_argument('--num_samples', default='1', help='采样 trial 次数（grid_search 时通常 1）')
    parser.add_argument('--result_save_path', default='automl_result.csv', help='结果 CSV 保存路径')
    args = parser.parse_args(argv)

    from ray import tune
    from ray.tune.schedulers import ASHAScheduler

    params = parse_params(args.params, tune)
    workdir = args.workdir or os.getcwd()
    result_save_path = (args.result_save_path if os.path.isabs(args.result_save_path)
                        else os.path.join(workdir, args.result_save_path))
    ctx = SimpleNamespace(workdir=workdir, command=args.command, outfile=args.outfile,
                          metric=args.metric, tune=tune, mode=args.mode,
                          result_save_path=result_save_path, metric_path='/metric.json')

    analysis = tune.run(lambda config: run_trial(config, ctx),
                        config=params, metric=args.metric, mode=args.mode,
                        num_samples=int(args.num_samples), scheduler=ASHAScheduler(),
                        include_dashboard=False)
    best_path = write_outputs(analysis, ctx)
    print('Ray Tune 搜索完成 → %s；最佳配置 %s；平行坐标图 /metric.json'
          % (result_save_path, best_path))
    return 0


if __name__ == '__main__':
    sys.exit(main())
