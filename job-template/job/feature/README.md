# feature 特征工程变换算子

基于 [scikit-learn](https://scikit-learn.org/) 与 [feature-engine](https://feature-engine.trainindata.com/)（均 BSD-3）的特征工程算子。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/feature:20270101`（在 `job-template/` 目录执行 `bash job/feature/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `feature`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`scikit-learn==1.5.2`、`feature-engine==1.8.3`、`pandas==2.2.3`

## 算法（`--algorithm`）

| 名称 | 实现 | 说明 |
| --- | --- | --- |
| `impute` | sklearn SimpleImputer | 缺失填充，`--strategy` mean/median/most_frequent/constant，constant 需 `--fill_value` |
| `encode` | sklearn OneHotEncoder | 独热编码（ignore 未知类别） |
| `scale` | sklearn StandardScaler | 数值标准化 |
| `outlier` | feature_engine Winsorizer | 异常值截断，`--capping_method` quantiles/gaussian/iqr，`--fold`，`--tail` |
| `discretize` | feature_engine EqualFrequencyDiscretiser | 等频分箱，`--q` 分箱数 |

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | transformer bundle（joblib）+ 可选变换结果 CSV / 指标 |
| predict | `--model_path --test_data --output` | 未参与变换的原始列 + 变换后特征列 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 行数/输入输出特征数/变换前后缺失率 JSON |

## 数据格式

CSV，`--features` 指定参与变换的列（留空为全部列）；数值类变换（scale/outlier/discretize/mean|median 填充）遇到非数值列显式报错。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `impute` | impute/encode/scale/outlier/discretize |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--features` | 空 | 参与变换的特征列，逗号分隔 |
| `--strategy` / `--fill_value` | `mean` / 空 | impute 策略与常数值 |
| `--capping_method` / `--fold` / `--tail` | `quantiles` / `0.05` / `both` | outlier 参数 |
| `--q` | `10` | discretize 分箱数 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 变换输出 / 指标路径 |

## 示例

```bash
python3 launcher.py --algorithm impute --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/feature-process/data-test1.csv \
  --features age,duration --strategy mean \
  --model_path /mnt/{{creator}}/pipeline/output/impute.joblib \
  --output /mnt/{{creator}}/pipeline/output/imputed.csv

python3 launcher.py --algorithm encode --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/feature-process/str_var_withy.csv \
  --features sex --model_path /mnt/{{creator}}/pipeline/output/encode.joblib \
  --output /mnt/{{creator}}/pipeline/output/encoded.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/feature ../.venv/bin/python -m unittest discover -s job/feature/tests
```
