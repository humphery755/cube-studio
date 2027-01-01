# svd 奇异值分解降维算子

基于 [scikit-learn](https://scikit-learn.org/)（BSD-3）`TruncatedSVD` 的降维算子。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/svd:20270101`（在 `job-template/` 目录执行 `bash job/svd/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `svd`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`scikit-learn==1.5.2`、`pandas==2.2.3`

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | 模型 bundle（joblib）+ 可选降维结果 CSV / 指标 |
| predict | `--model_path --test_data --output` | 降维结果 CSV（列 `svd_0..svd_k-1`） |
| evaluate | `--model_path --test_data --metrics_path` | 相对重构误差指标 JSON |

## 数据格式

CSV 数值特征列（`--features` 指定；留空为全部数值列，缺失/非有限值显式报错）。
`--n_components` 必须满足 `1 <= k < 特征数`。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `svd` | 算法名（注册表） |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--features` | 空 | 数值特征列，逗号分隔 |
| `--n_components` | `2` | 保留主成分个数 |
| `--random_state` | `42` | 随机种子 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 降维输出 / 指标路径 |

## 指标

`explained_variance_ratio_sum`（解释方差比之和）、`reconstruction_error`（`||X - X_rec||_F / ||X||_F`）。

## 示例

```bash
python3 launcher.py --algorithm svd --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --n_components 3 --model_path /mnt/{{creator}}/pipeline/output/svd.joblib \
  --output /mnt/{{creator}}/pipeline/output/svd_result.csv \
  --metrics_path /mnt/{{creator}}/pipeline/output/svd_metrics.json

python3 launcher.py --algorithm svd --mode predict \
  --model_path /mnt/{{creator}}/pipeline/output/svd.joblib \
  --test_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --output /mnt/{{creator}}/pipeline/output/svd_test.csv
```

## 测试

```bash
cd job-template && PYTHONPATH=job/svd ../.venv/bin/python -m unittest discover -s job/svd/tests
```
