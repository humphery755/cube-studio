# -*- coding: utf-8 -*-
"""hyperparameter-search-nni 算子（S3）。

流程：make_config（controll_template.yaml）→ nnictl create --foreground -p PORT1 →
sqlite 汇总 nni-result.csv + /metric.json（平台 S7 渲染平行坐标图）。
无死参数：官方 4 个预留参数里 algorithm_setting 接线进 tuner.classArgs，objective_* 剔除。
"""
import argparse
import csv
import json
import math
import os
import sqlite3
import subprocess
import sys

NNI_DEFAULT_DB = '/root/nni-experiments/_latest/db/nni.sqlite'


def _sanitize(obj):
    """递归把非有限数值（nan/inf）转 None——json.dump 默认会写 NaN/Infinity，前端 JSON.parse 拒收。"""
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


def _gpu_number(env):
    """KFJ_TASK_RESOURCE_GPU 形态 '1' / '1(显存)' / 空 / '0' → int。"""
    raw = (env.get('KFJ_TASK_RESOURCE_GPU') or '').strip()
    if not raw:
        return 0
    head = raw.split('(', 1)[0].strip()
    try:
        return int(head)
    except ValueError:
        return 0


def make_config(args, env):
    """拼 NNI 实验配置（searchSpace/并发/时长/GPU/tuner/trainingService）。"""
    try:
        search_space = json.loads(args.parameters or '{}')
    except (TypeError, ValueError) as e:
        raise ValueError('--parameters 不是合法 JSON: %s' % e)
    if not isinstance(search_space, dict):
        raise ValueError('--parameters 必须是搜索空间对象')

    class_args = {'optimize_mode': args.objective_type}
    if args.algorithm_setting:
        try:
            extra = json.loads(args.algorithm_setting)
        except (TypeError, ValueError) as e:
            raise ValueError('--algorithm_setting 不是合法 JSON: %s' % e)
        if not isinstance(extra, dict):
            raise ValueError('--algorithm_setting 必须是对象')
        class_args.update(extra)

    gpu = _gpu_number(env)
    return {
        'searchSpace': search_space,
        'trialConcurrency': int(args.parallel_trial_count),
        'trialCommand': args.command,
        'trialCodeDirectory': args.workdir,
        'maxExperimentDuration': '%ss' % int(args.max_exec_duration),
        'maxTrialNumber': int(args.max_trial_count),
        'trialGpuNumber': gpu,
        'tuner': {'name': args.algorithm_name, 'classArgs': class_args},
        'trainingService': {'platform': 'local', 'useActiveGpu': gpu > 0},
    }


def write_config(config, path):
    """写 controll_template.yaml（JSON 是 YAML 子集——零 pyyaml 依赖）。"""
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    return path


def run_nni(config_path, port):
    """前台启动 NNI 实验直至结束；失败显式上抛。"""
    cmd = ['nnictl', 'create', '--config', config_path, '--foreground', '-p', str(port)]
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError('nnictl create 失败（退出码 %s）' % result.returncode)


def collect_results(db_path, workdir, metric_path='/metric.json'):
    """从 NNI sqlite 汇总各 trial 参数+FINAL 指标 → nni-result.csv + /metric.json。

    无 FINAL 指标显式报错（不产出空 CSV）；结果库不存在显式报错。
    """
    if not os.path.exists(db_path):
        raise ValueError('NNI 结果库不存在: %s' % db_path)
    conn = sqlite3.connect(db_path)
    try:
        jobs = dict(conn.execute('SELECT trialJobId, hyperParameters FROM TrialJob').fetchall())
        finals = conn.execute("SELECT trialJobId, data FROM MetricData WHERE type='FINAL'").fetchall()
    finally:
        conn.close()
    if not finals:
        raise ValueError('NNI 结果库无 FINAL 指标（trial 未上报最终指标）: %s' % db_path)

    rows = []
    for trial_id, data in finals:
        row = dict(json.loads(jobs.get(trial_id) or '{}'))
        metrics = json.loads(data)
        row['result'] = metrics.get('default') if 'default' in metrics else next(iter(metrics.values()), None)
        rows.append(row)

    param_keys = []
    for row in rows:
        for key in row:
            if key != 'result' and key not in param_keys:
                param_keys.append(key)
    fieldnames = param_keys + ['result']

    csv_path = os.path.join(workdir, 'nni-result.csv')
    with open(csv_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, '') for k in fieldnames})

    option = {
        'metric_type': 'echart-parallel',
        'file_path': csv_path,
        'parallelAxis': [{'dim': i, 'name': k} for i, k in enumerate(fieldnames)],
        'series': [{'type': 'parallel', 'data': [[row.get(k, '') for k in fieldnames] for row in rows]}],
    }
    with open(metric_path, 'w', encoding='utf-8') as f:
        json.dump(_sanitize(option), f, ensure_ascii=False, indent=2, allow_nan=False)
    return len(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description='hyperparameter-search-nni')
    parser.add_argument('--workdir', required=True, help='代码/工作目录（trialCodeDirectory，结果 CSV 也写此）')
    parser.add_argument('--command', required=True, help='每个 trial 的启动命令')
    parser.add_argument('--parameters', required=True, help='NNI 搜索空间 JSON')
    parser.add_argument('--parallel_trial_count', default='3', help='并行 trial 数')
    parser.add_argument('--max_trial_count', default='12', help='最大 trial 数')
    parser.add_argument('--max_exec_duration', default='86400', help='最大实验时长（秒）')
    parser.add_argument('--objective_type', default='maximize', choices=['maximize', 'minimize'])
    parser.add_argument('--algorithm_name', default='Random', help='搜索算法（TPE/Random/Anneal/Evolution 等）')
    parser.add_argument('--algorithm_setting', default='', help='算法额外配置 JSON（并入 tuner.classArgs）')
    parser.add_argument('--nni_db', default=NNI_DEFAULT_DB, help='NNI sqlite 结果库路径')
    args = parser.parse_args(argv)

    config = make_config(args, os.environ)
    config_path = write_config(config, os.path.join(args.workdir, 'controll_template.yaml'))
    port = os.environ.get('PORT1') or '80'
    run_nni(config_path, port)
    rows = collect_results(args.nni_db, args.workdir)
    print('NNI 实验完成，汇总 %d 个 trial → %s/nni-result.csv；平行坐标图 → /metric.json' % (rows, args.workdir))
    return 0


if __name__ == '__main__':
    sys.exit(main())
