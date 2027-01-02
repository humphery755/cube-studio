"""传统机器学习算子 launcher：--algorithm 注册表 + --mode train/predict/evaluate/search

模型产物是一个 joblib bundle：
{'algorithm','task_type','features','label','pipeline','label_encoder'|None,'metrics'}
其中 pipeline = ColumnTransformer(数值直通 + 类别 one-hot) + estimator，特征列名由 bundle 记录，
predict/evaluate 按 bundle.features 取列。失败以非零退出码暴露。
"""
import argparse
import json
import os
import sys
import traceback

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.model_selection import GridSearchCV, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, OneHotEncoder

from algorithms import ALGORITHMS
from metrics import classification_metrics, clustering_metrics, regression_metrics
from table_io import read_table, resolve_columns, write_table


def build_parser():
    parser = argparse.ArgumentParser('传统机器学习算子（训练/预测/评估/超参搜索）')
    parser.add_argument('--algorithm', default=None, help='算法名，train/search 必填（取值见 README）；evaluate/predict 从模型 bundle 读取')
    parser.add_argument('--mode', default='train', help='train/predict/evaluate/search')
    parser.add_argument('--train_data', default=None, help='训练数据表（train/search 必填）')
    parser.add_argument('--test_data', default=None, help='待预测/评估的数据表')
    parser.add_argument('--label', default=None, help='监督学习的目标列')
    parser.add_argument('--features', default=None, help='特征列，逗号分隔；留空表示除 label 外全部列')
    parser.add_argument('--test_size', type=float, default=0.2, help='留出评估比例，0 表示不划分')
    parser.add_argument('--model_path', default=None, help='模型 bundle 的 joblib 路径')
    parser.add_argument('--metrics_path', default=None, help='评估指标 JSON 输出路径')
    parser.add_argument('--output', default=None, help='predict 模式的预测结果 CSV')
    parser.add_argument('--param_grid', default=None, help='search 模式的超参网格 JSON')
    parser.add_argument('--order', default=None, help='arima 的 p,d,q，逗号分隔')
    parser.add_argument('--lags', type=int, default=None, help='ar 的滞后阶数')
    parser.add_argument('--random_state', type=int, default=42)
    return parser


def build_pipeline(estimator, features_df):
    """数值列直通、类别列 one-hot（忽略未知类别），再接 estimator"""
    numeric = [c for c in features_df.columns
               if pd.api.types.is_numeric_dtype(features_df[c]) and not pd.api.types.is_bool_dtype(features_df[c])]
    categorical = [c for c in features_df.columns if c not in numeric]
    transformer = ColumnTransformer([
        ('num', 'passthrough', numeric),
        ('cat', OneHotEncoder(handle_unknown='ignore'), categorical),
    ])
    return Pipeline([('prep', transformer), ('model', estimator)])


def write_metrics(metrics, metrics_path):
    parent = os.path.dirname(metrics_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(metrics_path, 'w', encoding='utf-8') as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)


def load_bundle(model_path):
    if not model_path:
        raise ValueError('必须提供 --model_path')
    bundle = joblib.load(model_path)
    for key in ('algorithm', 'task_type', 'features', 'pipeline'):
        if key not in bundle:
            raise ValueError('模型文件不是本算子产出的 bundle（缺字段 %s）: %s' % (key, model_path))
    return bundle


def _supervised_features(df, args):
    label = args.label
    if not label:
        raise ValueError('监督学习必须提供 --label')
    if label not in df.columns:
        raise ValueError('标签列不存在: %s' % label)
    features = resolve_columns(df, args.features) if args.features else [c for c in df.columns if c != label]
    features = [c for c in features if c != label]
    if not features:
        raise ValueError('没有可用于训练的特征列')
    return features, label


def _metric_fn(task_type, y_true, y_pred):
    if task_type == 'classification':
        classes = sorted(set(y_true))
        if len(classes) <= 2:
            # 二分类：标签不是 0/1 时按排序序推导正类（sklearn 的 pos_label 默认 1 只适用于 0/1 标签）
            average, pos_label = 'binary', (classes[1] if classes != [0, 1] else 1)
        else:
            average, pos_label = 'macro', 1
        return classification_metrics(y_true, y_pred, average=average, pos_label=pos_label)
    return regression_metrics(y_true, y_pred)


def _series_of(df, args, name):
    label = args.label
    if not label:
        raise ValueError('%s 必须提供 --label（时序序列所在列）' % name)
    if label not in df.columns:
        raise ValueError('序列列不存在: %s' % label)
    series = df[label]
    if not pd.api.types.is_numeric_dtype(series):
        raise ValueError('序列列 %s 必须是数值类型' % label)
    return series.astype(float)


def _train_timeseries(args, spec, df):
    """时序路径：statsmodels 模型按 --order/--lags 构造，bundle.pipeline 是拟合结果"""
    series = _series_of(df, args, args.algorithm)
    if args.algorithm == 'arima':
        order = str(args.order or '1,1,1').split(',')
        if len(order) != 3:
            raise ValueError('--order 必须是 p,d,q 三个整数，逗号分隔，当前: %s' % args.order)
        model = spec.factory()(series, order=tuple(int(v) for v in order))
    else:
        model = spec.factory()(series, lags=args.lags or 5)
    fitted = model.fit()
    fitted_values = fitted.fittedvalues.dropna()
    actual = series.loc[fitted_values.index]
    metrics = regression_metrics(actual, fitted_values)
    bundle = {
        'algorithm': args.algorithm, 'task_type': spec.task_type, 'features': [args.label],
        'label': args.label, 'pipeline': fitted, 'label_encoder': None, 'metrics': metrics,
    }
    return bundle


def train(args):
    if args.algorithm not in ALGORITHMS:
        raise ValueError('未知算法: %s（已注册: %s）' % (args.algorithm, ','.join(sorted(ALGORITHMS))))
    spec = ALGORITHMS[args.algorithm]
    if not args.train_data:
        raise ValueError('train 模式必须提供 --train_data')
    if not args.model_path:
        raise ValueError('train 模式必须提供 --model_path')
    df = read_table(args.train_data)

    if spec.task_type == 'timeseries':
        bundle = _train_timeseries(args, spec, df)
        metrics = bundle['metrics']
    elif spec.task_type == 'clustering':
        features = resolve_columns(df, args.features, numeric_only=True)
        if not features:
            raise ValueError('聚类需要至少一个数值特征列')
        pipeline = build_pipeline(spec.factory(), df[features])
        pipeline.fit(df[features])
        transformed = pipeline.named_steps['prep'].transform(df[features])
        labels = pipeline.named_steps['model'].labels_
        metrics = clustering_metrics(transformed, labels)
        bundle = {
            'algorithm': args.algorithm, 'task_type': spec.task_type, 'features': list(features),
            'label': None, 'pipeline': pipeline, 'label_encoder': None, 'metrics': metrics,
        }
    else:
        features, label = _supervised_features(df, args)
        X = df[features]
        y = df[label]
        pipeline = build_pipeline(spec.factory(), X)
        label_encoder = None
        if spec.task_type == 'classification':
            label_encoder = LabelEncoder()
            y_fit = label_encoder.fit_transform(y)
        else:
            y_fit = y
        metrics = {}
        if args.test_size and args.test_size > 0:
            X_train, X_test, y_train, y_test = train_test_split(
                X, y_fit, test_size=args.test_size, random_state=args.random_state)
            pipeline.fit(X_train, y_train)
            metrics = _metric_fn(spec.task_type, y_test, pipeline.predict(X_test))
        else:
            pipeline.fit(X, y_fit)
        bundle = {
            'algorithm': args.algorithm, 'task_type': spec.task_type, 'features': list(features),
            'label': label, 'pipeline': pipeline, 'label_encoder': label_encoder, 'metrics': metrics,
        }

    parent = os.path.dirname(args.model_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    joblib.dump(bundle, args.model_path)
    if args.metrics_path:
        write_metrics(metrics, args.metrics_path)
    return bundle


def _features_of(bundle, df):
    missing = [c for c in bundle['features'] if c not in df.columns]
    if missing:
        raise ValueError('数据缺少模型特征列: %s' % ','.join(map(str, missing)))
    return df[bundle['features']]


def _predict_labels(bundle, features_df):
    """预测并还原原始标签：分类模型经 LabelEncoder 训练，输出必须映射回原值"""
    predicted = bundle['pipeline'].predict(features_df)
    if bundle.get('label_encoder') is not None:
        predicted = bundle['label_encoder'].inverse_transform(predicted)
    return predicted


def predict(args):
    if not args.test_data:
        raise ValueError('predict 模式必须提供 --test_data')
    if not args.output:
        raise ValueError('predict 模式必须提供 --output')
    bundle = load_bundle(args.model_path)
    df = read_table(args.test_data)
    result = df.copy()
    if bundle['task_type'] == 'timeseries':
        # 时序按训练序列末端向前预测，步数取测试数据行数
        result['prediction'] = list(bundle['pipeline'].forecast(steps=len(df)))
    else:
        result['prediction'] = _predict_labels(bundle, _features_of(bundle, df))
    write_table(result, args.output)


def evaluate(args):
    if not args.test_data:
        raise ValueError('evaluate 模式必须提供 --test_data')
    bundle = load_bundle(args.model_path)
    df = read_table(args.test_data)
    label = bundle.get('label') or args.label
    if not label or label not in df.columns:
        raise ValueError('evaluate 模式需要数据中包含标签列（--label）')
    if bundle['task_type'] == 'timeseries':
        forecast = list(bundle['pipeline'].forecast(steps=len(df)))
        metrics = regression_metrics(df[label].astype(float), forecast)
    else:
        y_pred = _predict_labels(bundle, _features_of(bundle, df))
        metrics = _metric_fn(bundle['task_type'], df[label], y_pred)
    if not args.metrics_path:
        raise ValueError('evaluate 模式必须提供 --metrics_path')
    write_metrics(metrics, args.metrics_path)


def search(args):
    """单机网格超参搜索：GridSearchCV 包住特征预处理 pipeline，参数键形如 model__xxx"""
    if args.algorithm not in ALGORITHMS:
        raise ValueError('未知算法: %s（已注册: %s）' % (args.algorithm, ','.join(sorted(ALGORITHMS))))
    spec = ALGORITHMS[args.algorithm]
    if spec.task_type not in ('classification', 'regression'):
        raise ValueError('search 只支持监督算法，%s 的任务类型是 %s' % (args.algorithm, spec.task_type))
    if not args.param_grid:
        raise ValueError('search 必须提供 --param_grid（JSON，键形如 model__n_estimators）')
    try:
        grid = json.loads(args.param_grid)
    except ValueError as e:
        raise ValueError('--param_grid 不是合法 JSON: %s' % e) from e
    if not args.model_path:
        raise ValueError('search 模式必须提供 --model_path')
    df = read_table(args.train_data) if args.train_data else None
    if df is None:
        raise ValueError('search 模式必须提供 --train_data')

    features, label = _supervised_features(df, args)
    X, y = df[features], df[label]
    pipeline = build_pipeline(spec.factory(), X)
    label_encoder = None
    if spec.task_type == 'classification':
        label_encoder = LabelEncoder()
        y = label_encoder.fit_transform(y)
    scoring = 'accuracy' if spec.task_type == 'classification' else 'r2'
    grid_search = GridSearchCV(pipeline, grid, cv=3, scoring=scoring)
    grid_search.fit(X, y)
    best_params = {key: (value if isinstance(value, (int, float, str, bool, type(None))) else str(value))
                   for key, value in grid_search.best_params_.items()}
    metrics = {'best_params': best_params, 'best_score': float(grid_search.best_score_)}
    bundle = {
        'algorithm': args.algorithm, 'task_type': spec.task_type, 'features': list(features),
        'label': label, 'pipeline': grid_search.best_estimator_,
        'label_encoder': label_encoder, 'metrics': metrics,
    }
    parent = os.path.dirname(args.model_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    joblib.dump(bundle, args.model_path)
    if args.metrics_path:
        write_metrics(metrics, args.metrics_path)


def run(args):
    if args.mode == 'train':
        train(args)
    elif args.mode == 'predict':
        predict(args)
    elif args.mode == 'evaluate':
        evaluate(args)
    elif args.mode == 'search':
        search(args)
    else:
        raise ValueError('不支持的 --mode: %s（当前支持 train/predict/evaluate/search）' % args.mode)


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except Exception as e:
        # 失败必须可见：完整栈 + 非零退出码，不吞异常
        traceback.print_exc()
        print('算子执行失败: %s' % e, file=sys.stderr)
        return 1
    print('算法 %s（%s）执行完成' % (args.algorithm or 'bundle', args.mode))
    return 0


if __name__ == '__main__':
    sys.exit(main())
