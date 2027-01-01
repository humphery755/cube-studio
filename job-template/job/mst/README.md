# mst 最小生成树算子

基于 [networkx](https://networkx.org/)（BSD-3）的最小生成树算子（Kruskal / Prim）。

- 镜像：`ccr.ccs.tencentyun.com/cube-studio/mst:20270101`（在 `job-template/` 目录执行 `bash job/mst/build.sh`）
- 入口：`python3 launcher.py`（种子模板键 `mst`，补丁见 `docs/superpowers/plans/patches/2027-01-01-f2b.json`）
- 依赖：`networkx==3.2.1`、`pandas==2.2.3`

## 算法（`--algorithm`）

`kruskal`（默认）与 `prim`，对应 `networkx.minimum_spanning_tree` 的算法选项。

## 模式

| 模式 | 必填参数 | 产物 |
| --- | --- | --- |
| train | `--train_data --model_path` | MST 配置与边表 bundle（joblib）+ 可选边表 CSV / 指标 |
| predict | `--model_path --test_data --output` | 输入图按保存配置计算的 MST 边表 CSV |
| evaluate | `--model_path --test_data --metrics_path` | 节点/边数/总权重/连通分量/是否生成森林 JSON |

## 数据格式

CSV 边表：`--source_col`（默认 `source`）、`--target_col`（默认 `target`）、
`--weight_col`（默认 `weight`，留空则所有边权重为 1）。无向图；平行边取最小权重，自环忽略，权重必须为有限数。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--algorithm` | `kruskal` | kruskal / prim |
| `--mode` | `train` | train / predict / evaluate |
| `--train_data` / `--test_data` | 空 | 边表 CSV |
| `--source_col` / `--target_col` / `--weight_col` | `source` / `target` / `weight` | 列名 |
| `--model_path` / `--output` / `--metrics_path` | 空 | 模型 / MST 边表 / 指标路径 |

## 示例

```bash
python3 launcher.py --algorithm kruskal --mode train \
  --train_data /mnt/{{creator}}/pipeline/example/mst/edges.csv \
  --source_col source --target_col target --weight_col weight \
  --model_path /mnt/{{creator}}/pipeline/output/mst.joblib \
  --output /mnt/{{creator}}/pipeline/output/mst_edges.csv \
  --metrics_path /mnt/{{creator}}/pipeline/output/mst_metrics.json
```

## 测试

```bash
cd job-template && PYTHONPATH=job/mst ../.venv/bin/python -m unittest discover -s job/mst/tests
```
