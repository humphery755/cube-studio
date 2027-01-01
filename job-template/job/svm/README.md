# svm 支持向量机分类/回归算子

基于 [scikit-learn](https://scikit-learn.org/)（BSD-3）`SVC` / `SVR` 的支持向量机算子。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/svm:20270101`（在 `job-template/` 目录执行 `bash job/svm/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `svm`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`scikit-learn==1.5.2`、`pandas==2.2.3`

## 算法（`--algorithm`）

| 名称 | 任务 | sklearn 模型 |
| --- | --- | --- |
| `svc` | 分类 | SVC |
| `svr` | 回归 | SVR |

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --label --model_path` | 预处理+模型 pipeline bundle（joblib）+ 可选指标 |
| predict | `--model_path --test_data --output` | 带 `prediction`（原始标签）列的 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 分类/回归指标 JSON |

## 预处理

数值列直通、类别列 `OneHotEncoder(handle_unknown='ignore')`；分类标签经 `LabelEncoder` 编码，预测还原原始标签。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `svc` | svc / svr |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--label` / `--features` | 空 | 目标列 / 特征列（留空为除 label 外全部列） |
| `--test_size` | `0.2` | 留出评估比例，0 表示不划分 |
| `--kernel` | `rbf` | linear / poly / rbf / sigmoid |
| `--C` / `--gamma` | `1.0` / `scale` | 惩罚系数 / 核系数 |
| `--epsilon` | `0.1` | SVR 不敏感带宽度 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 预测 / 指标路径 |
| `--random_state` | `42` | 随机种子 |

## 示例

```bash
python3 launcher.py --algorithm svc --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --label y --features age,duration,campaign --kernel rbf --C 2.0 \
  --model_path /mnt/{{creator}}/pipeline/output/svm.joblib \
  --metrics_path /mnt/{{creator}}/pipeline/output/svm_metrics.json

python3 launcher.py --algorithm svr --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --label duration --features age,campaign --model_path /mnt/{{creator}}/pipeline/output/svr.joblib
```

## 测试

```bash
cd job-template && PYTHONPATH=job/svm ../.venv/bin/python -m unittest discover -s job/svm/tests
```
