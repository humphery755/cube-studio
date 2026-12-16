# ml-process 传统机器学习算子

`--algorithm` 注册表 + `--mode train/predict/evaluate/search`。平台种子见
`myapp/init/init-job-template.json`「机器学习算法」组与「机器学习框架」组（sklearn 模板）、
「模型处理」组（model-evaluation 模板），
镜像 `ccr.ccs.tencentyun.com/cube-studio/ml-process:20261215`（在 `job-template/` 目录执行 `bash job/ml-process/build.sh`）。

## 模式

| mode | 必填参数 | 产物 |
|---|---|---|
| train | `--algorithm --train_data --model_path`（监督需 `--label`） | 模型 bundle（joblib）+ 可选 `--metrics_path` 指标 JSON |
| predict | `--model_path --test_data --output` | 带 `prediction` 列的 CSV |
| evaluate | `--model_path --test_data --label --metrics_path` | 指标 JSON |
| search | `--algorithm --train_data --label --param_grid --model_path` | 最优参数/得分 + 最优模型 bundle |

## 算法

| algorithm | 任务类型 | 说明 |
|---|---|---|
| lr / bayesian | 分类 | 逻辑回归 / 朴素贝叶斯 |
| decision_tree / random_forest / random_forest_regression / gbdt / adaboost | 分类（rf-regression 为回归） | 树与集成 |
| knn / lda | 分类 | 近邻 / 线性判别 |
| lightgbm / catboost | 分类 | 提升树（xgboost 另有独立算子目录） |
| kmeans | 聚类 | 无 label，指标为轮廓系数与簇内平方和 |
| arima / ar | 时序 | `--order p,d,q` / `--lags`；`--label` 为序列列 |

## 参数

- `--features`：特征列，逗号分隔；留空表示除 label 外全部列（数值直通、类别 one-hot）
- `--test_size`：train 留出评估比例，默认 0.2，0 表示不划分
- `--param_grid`：search 的 JSON 网格，键作用于 pipeline 的 model 步，如 `{"model__n_estimators": [50, 100]}`
- `--random_state`：默认 42

## 模型 bundle

`{'algorithm','task_type','features','label','pipeline','label_encoder'|None,'metrics'}`。
pipeline = ColumnTransformer(数值直通 + 类别 one-hot) + estimator；时序算法的 pipeline 是 statsmodels 拟合结果。

## 示例

```bash
# 训练 + 留出评估
python3 launcher.py --algorithm random_forest --mode train \
  --train_data /mnt/admin/pipeline/example/sklearn/ml-label.csv --label y \
  --model_path /mnt/admin/output/rf.joblib --metrics_path /mnt/admin/output/rf_metrics.json

# 超参搜索
python3 launcher.py --algorithm random_forest --mode search --train_data ml-label.csv --label y \
  --param_grid '{"model__n_estimators": [50, 100], "model__max_depth": [3, 5]}' \
  --model_path rf_best.joblib --metrics_path rf_search.json

# 时序
python3 launcher.py --algorithm arima --mode train --order 1,1,1 \
  --train_data series.csv --label euribor3m --model_path arima.joblib
```

示例数据：`myapp/example/pipeline/sklearn/ml-label.csv`（银行营销，4119 行，含标签 y）。
