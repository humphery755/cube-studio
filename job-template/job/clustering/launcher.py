# -*- coding: utf-8 -*-
"""聚类算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate

上游库 scikit-learn KMeans/DBSCAN/AgglomerativeClustering（BSD-3）。
"""
import argparse
import sys
import traceback

from algorithms import ALGORITHMS


def build_parser():
    parser = argparse.ArgumentParser('聚类算子（sklearn KMeans/DBSCAN/层次聚类）')
    parser.add_argument('--algorithm', default='kmeans', help='算法名: kmeans / dbscan / agglomerative')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate')
    parser.add_argument('--train_data', default=None, help='训练数据 CSV')
    parser.add_argument('--test_data', default=None, help='predict/evaluate 输入数据 CSV')
    parser.add_argument('--features', default=None, help='数值特征列，逗号分隔；留空为全部数值列')
    parser.add_argument('--n_clusters', type=int, default=3, help='簇数（kmeans/agglomerative）')
    parser.add_argument('--eps', type=float, default=0.5, help='DBSCAN 邻域半径')
    parser.add_argument('--min_samples', type=int, default=5, help='DBSCAN 核心点最小邻域样本数')
    parser.add_argument('--linkage', default='ward', help='层次聚类连接方式: ward/complete/average/single')
    parser.add_argument('--model_path', default=None, help='模型 bundle 路径（joblib）')
    parser.add_argument('--output', default=None, help='带 cluster 列的 CSV 输出路径（train/predict）')
    parser.add_argument('--metrics_path', default=None, help='训练/评估指标 JSON 输出路径')
    parser.add_argument('--random_state', type=int, default=42, help='随机种子')
    return parser


def dispatch(args, registry=None):
    """按 --algorithm/--mode 分发到算法处理器；registry 可注入用于单测"""
    registry = ALGORITHMS if registry is None else registry
    if args.mode not in ('train', 'predict', 'evaluate'):
        raise ValueError('不支持的 --mode: %s（当前支持 train/predict/evaluate）' % args.mode)
    spec = registry.get(args.algorithm)
    if spec is None:
        raise ValueError('未知算法: %s（已注册: %s）' % (args.algorithm, ','.join(sorted(registry))))
    handler = getattr(spec, args.mode)
    if handler is None:
        raise ValueError('算法 %s 不支持 --mode %s' % (args.algorithm, args.mode))
    return handler(args)


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        dispatch(args)
    except Exception as e:
        # 失败必须可见：完整栈 + 非零退出码，不吞异常
        traceback.print_exc()
        print('算子执行失败: %s' % e, file=sys.stderr)
        return 1
    print('算法 %s（%s）执行完成' % (args.algorithm, args.mode))
    return 0


if __name__ == '__main__':
    sys.exit(main())
