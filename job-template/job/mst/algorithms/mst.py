# -*- coding: utf-8 -*-
"""最小生成树（networkx，BSD-3，薄封装）

输入边表 CSV：source_col + target_col + 可选 weight_col；无向图（平行边取最小权重，
自环忽略）。train 计算 MST 并保存边表与参数；predict 按保存的算法/列配置对输入图
重算 MST；evaluate 输出测试图 MST 的节点/边数/总权重/连通分量数。
"""
import math

from table_io import ensure_parent, read_table, write_json, write_table


def _read_graph(path, source_col, target_col, weight_col, algorithm):
    import networkx as nx
    import pandas as pd
    if algorithm not in ('kruskal', 'prim'):
        raise ValueError('不支持的 --algorithm: %s（kruskal/prim）' % algorithm)
    df = read_table(path)
    for col in (source_col, target_col):
        if col not in df.columns:
            raise ValueError('列不存在: %s（可用列: %s）' % (col, ','.join(map(str, df.columns))))
    if weight_col and weight_col not in df.columns:
        raise ValueError('权重列不存在: %s（可用列: %s）' % (weight_col, ','.join(map(str, df.columns))))
    if df.empty:
        raise ValueError('边数据为空: %s' % path)
    graph = nx.Graph()
    for idx, row in df.iterrows():
        if pd.isna(row[source_col]) or pd.isna(row[target_col]):
            raise ValueError('第 %d 行端点为空' % (idx + 2))
        weight = float(row[weight_col]) if weight_col else 1.0
        if not math.isfinite(weight):
            raise ValueError('第 %d 行权重非有限值' % (idx + 2))
        source = str(row[source_col])
        target = str(row[target_col])
        if source == target:
            continue
        if graph.has_edge(source, target):
            if weight < graph[source][target]['weight']:
                graph[source][target]['weight'] = weight
        else:
            graph.add_edge(source, target, weight=weight)
    if graph.number_of_edges() == 0:
        raise ValueError('边数据中没有有效边: %s' % path)
    return df, graph


def _compute_mst(path, algorithm, source_col, target_col, weight_col):
    import networkx as nx
    _df, graph = _read_graph(path, source_col, target_col, weight_col, algorithm)
    tree = nx.minimum_spanning_tree(graph, weight='weight', algorithm=algorithm)
    edges = []
    for source, target, data in tree.edges(data=True):
        edges.append({'source': str(source), 'target': str(target), 'weight': float(data['weight'])})
    edges.sort(key=lambda e: (e['source'], e['target']))
    components = nx.number_connected_components(graph)
    metrics = {
        'n_nodes': int(graph.number_of_nodes()),
        'n_edges': int(tree.number_of_edges()),
        'total_weight': float(sum(e['weight'] for e in edges)),
        'n_components': int(components),
    }
    return metrics, edges


def _edges_frame(edges):
    import pandas as pd
    return pd.DataFrame(edges, columns=['source', 'target', 'weight'])


def _load_bundle(model_path):
    import joblib
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'source_col', 'target_col', 'weight_col', 'edges'):
        if key not in bundle:
            raise ValueError('模型文件不是 mst 算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def train(args):
    import joblib
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    metrics, edges = _compute_mst(args.train_data, args.algorithm, args.source_col,
                                  args.target_col, args.weight_col)
    bundle = {
        'algorithm': args.algorithm, 'source_col': args.source_col,
        'target_col': args.target_col, 'weight_col': args.weight_col,
        'edges': edges, 'metrics': metrics,
    }
    ensure_parent(args.model_path)
    joblib.dump(bundle, args.model_path)
    if args.output:
        write_table(_edges_frame(edges), args.output)
    if args.metrics_path:
        write_json(metrics, args.metrics_path)
    return bundle


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = _load_bundle(args.model_path)
    _metrics, edges = _compute_mst(args.test_data, bundle['algorithm'], bundle['source_col'],
                                   bundle['target_col'], bundle['weight_col'])
    write_table(_edges_frame(edges), args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    bundle = _load_bundle(args.model_path)
    metrics, _edges = _compute_mst(args.test_data, bundle['algorithm'], bundle['source_col'],
                                   bundle['target_col'], bundle['weight_col'])
    metrics['is_forest'] = metrics['n_edges'] == metrics['n_nodes'] - metrics['n_components']
    write_json(metrics, args.metrics_path)
    return metrics
