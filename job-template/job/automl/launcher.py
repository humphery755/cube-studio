"""automl-train 算子：用 FLAML（MIT）做表格数据自动选模与调参。

不自研训练/调参/选模逻辑：直接调用 `flaml.AutoML().fit(dataframe=df, label=..., task=..., metric=...,
time_budget=..., estimator_list=..., seed=...)`，产出：
- <model_dir>/automl.pkl     训练完成的 AutoML 实例（pickle，服务端 server.py 加载）
- <model_dir>/metrics.json   最优学习器/配置/验证损失等结果（平台「自动学习结果」展示）
"""
import argparse
import json
import os
import pickle
import sys

import pandas as pd

# 场景 → FLAML task（与平台 myapp/utils/automl.py 的 AUTOML_SCENES 保持一致）
SCENE_TASKS = {
    'tabular_classification': 'classification',
    'tabular_regression': 'regression',
}


def scene_task(scene):
    if scene not in SCENE_TASKS:
        raise ValueError('不支持的自动学习场景: %s（可选：%s）' % (scene, ','.join(SCENE_TASKS)))
    return SCENE_TASKS[scene]


def parse_estimator_list(text):
    if not text:
        return None
    items = [item.strip() for item in str(text).split(',') if item.strip()]
    return items or None


def load_dataset(train_data, label_column):
    """读取 CSV/TSV 训练数据并校验标签列（FLAML fit 的 dataframe/label 形态）。"""
    if not os.path.isfile(train_data):
        raise FileNotFoundError('训练数据不存在: %s' % train_data)
    separator = '\t' if train_data.lower().endswith('.tsv') else ','
    dataframe = pd.read_csv(train_data, sep=separator)
    if label_column not in dataframe.columns:
        raise ValueError('训练数据缺少标签列 %s（现有列：%s）' % (
            label_column, ','.join(str(c) for c in dataframe.columns)))
    dataframe = dataframe.dropna(subset=[label_column])
    if len(dataframe) < 4:
        raise ValueError('训练数据行数不足（至少 4 行有效样本）: %d' % len(dataframe))
    return dataframe


def train(name, scene, train_data, label_column, model_dir, metric='', time_budget=60,
          estimator_list=None, seed=42):
    """FLAML 自动学习训练，返回 metrics 字典（同时写 automl.pkl / metrics.json）。"""
    try:
        from flaml import AutoML
    except ImportError as e:
        raise RuntimeError('未安装 FLAML，无法训练（pip install "flaml[automl]"）') from e
    task = scene_task(scene)
    dataframe = load_dataset(train_data, label_column)
    automl = AutoML()
    fit_kwargs = {
        'dataframe': dataframe,
        'label': label_column,
        'task': task,
        'time_budget': int(time_budget),
        'seed': int(seed),
    }
    if metric:
        fit_kwargs['metric'] = metric
    if estimator_list:
        fit_kwargs['estimator_list'] = estimator_list
    automl.fit(**fit_kwargs)
    if automl.best_estimator is None:
        raise RuntimeError('FLAML 未找到可用模型（检查时间预算与数据质量）')

    os.makedirs(model_dir, exist_ok=True)
    model_file = os.path.join(model_dir, 'automl.pkl')
    with open(model_file, 'wb') as f:
        pickle.dump(automl, f)
    metrics = {
        'name': name,
        'scene': scene,
        'task': task,
        'metric': metric or getattr(automl, 'metric', ''),
        'best_estimator': automl.best_estimator,
        'best_config': automl.best_config,
        'best_loss': float(automl.best_loss) if automl.best_loss is not None else None,
        'label_column': label_column,
        'feature_columns': [str(c) for c in dataframe.columns if c != label_column],
        'train_rows': int(len(dataframe)),
        'model_file': model_file,
        'framework': 'FLAML',
    }
    with open(os.path.join(model_dir, 'metrics.json'), 'w', encoding='utf-8') as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    return metrics


def main(argv=None):
    parser = argparse.ArgumentParser('automl-train')
    parser.add_argument('--name', required=True)
    parser.add_argument('--scene', required=True)
    parser.add_argument('--train_data', required=True)
    parser.add_argument('--label_column', required=True)
    parser.add_argument('--model_dir', required=True)
    parser.add_argument('--metric', default='')
    parser.add_argument('--time_budget', type=int, default=60)
    parser.add_argument('--estimator_list', default='')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args(argv)
    try:
        metrics = train(
            name=args.name, scene=args.scene, train_data=args.train_data,
            label_column=args.label_column, model_dir=args.model_dir, metric=args.metric,
            time_budget=args.time_budget, estimator_list=parse_estimator_list(args.estimator_list),
            seed=args.seed)
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
        return 0
    except Exception as e:
        print('automl-train 失败: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
