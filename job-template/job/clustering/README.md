# clustering 聚类算子

基于 [scikit-learn](https://scikit-learn.org/)（BSD-3）`KMeans` / `DBSCAN` / `AgglomerativeClustering` 的聚类算子。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/clustering:20270101`（在 `job-template/` 目录执行 `bash job/clustering/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `clustering`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`scikit-learn==1.5.2`、`pandas==2.2.3`

## 算法（`--algorithm`）

| 名称 | 模型 | 支持 predict |
| --- | --- | --- |
| `kmeans` | KMeans（n_init=10） | 是 |
| `dbscan` | DBSCAN | 否（显式报错） |
| `agglomerative` | AgglomerativeClustering（ward/complete/average/single） | 否（显式报错） |

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | 模型 bundle（joblib）+ 可选带 `cluster` 列 CSV / 指标 |
| predict | `--model_path --test_data --output` | 带 `cluster` 列 CSV（仅 kmeans） |
| evaluate | `--model_path --test_data --metrics_path` | 轮廓系数/DB/CH/簇数/噪声点/ inertia JSON |

## 数据格式

CSV 数值特征列（`--features` 指定；留空为全部数值列，缺失/非有限值显式报错）。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `kmeans` | kmeans / dbscan / agglomerative |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 输入数据 CSV |
| `--features` | 空 | 数值特征列，逗号分隔 |
| `--n_clusters` | `3` | 簇数（kmeans/agglomerative） |
| `--eps` / `--min_samples` | `0.5` / `5` | DBSCAN 参数 |
| `--linkage` | `ward` | 层次聚类连接方式 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / 聚类输出 / 指标路径 |
| `--random_state` | `42` | 随机种子 |

## 示例

```bash
python3 launcher.py --algorithm kmeans --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/sklearn/ml-label.csv \
  --features age,duration,campaign --n_clusters 3 \
  --model_path /mnt/{{creator}}/pipeline/output/kmeans.joblib \
  --output /mnt/{{creator}}/pipeline/output/kmeans_cluster.csv \
  --metrics_path /mnt/{{creator}}/pipeline/output/kmeans_metrics.json
```

## 测试

```bash
cd job-template && PYTHONPATH=job/clustering ../.venv/bin/python -m unittest discover -s job/clustering/tests
```
