# data-process 特征处理算子（23 个）

单 launcher 多 `--process_type`。平台种子见 `myapp/init/init-job-template.json`「特征处理」组，
镜像 `ccr.ccs.tencentyun.com/cube-studio/data-process:20261215`（构建：在 `job-template/` 目录执行 `bash job/data-process/build.sh`）。

## 通用参数

- `--input`：输入表格文件（csv/tsv/json/jsonl），可逗号分隔或多次给出
- `--output`：输出 CSV 路径；多输出算子（`data_split` 行拆分）填目录，产出 `train.csv` / `test.csv`
- 失败以非零退出码暴露，不静默兜底

## 算子与参数

| process_type | 独有参数（默认值） | 说明 |
|---|---|---|
| drop_duplicates | `--subset`(全部列)、`--keep`(first) | 去重，keep 支持 first/last/none |
| drop_high_missing | `--threshold`(0.5)、`--columns` | 删除缺失率**大于**阈值的列 |
| drop_stablize | `--threshold`(0.95)、`--columns` | 删除单一值占比大于阈值的列 |
| fill_missing | `--strategy`(mean)、`--fill_value`、`--columns` | mean/median/mode/constant/ffill/bfill；mean/median 仅数值列 |
| one_hot | `--columns`(必填)、`--drop_first`(false)、`--max_categories`(20) | 类别超限报错 |
| calculate_metric | — | 每列统计量表（dtype/count/missing/mean/std/min/q25/median/q75/max） |
| outlier_detection | `--method`(zscore)、`--threshold`(zscore 3 / iqr 1.5)、`--action`(remove)、`--columns` | zscore/iqr × remove/clip/flag |
| pca | `--n_components`(2)、`--columns`、`--whiten`(false) | 输出 PC1..PCn |
| calculate_correlation | `--method`(pearson) | pearson/spearman/kendall 相关系数矩阵 |
| feature_combine | `--expressions`(必填) | `新列=A*B,新列2=C-D`（pandas eval） |
| feature_importance | `--label`(必填)、`--method`(random_forest)、`--metrics` | rf/logistic_regression/xgboost；metrics 可选 iv,mutual_info,variance |
| hadamard_multiply | — | 两个输入文件数值列按位置逐元素相乘 |
| union_join_data | `--mode`(union)、`--on`、`--how`(inner) | union 拼接 / join 按 --on 联接 |
| run_sql | `--sql`(必填) | 输入表注册为 t1..tn，内存 sqlite 执行 |
| sort | `--by`(必填)、`--ascending`(true)、`--na_position`(last) | — |
| index_process | `--operation`(add_index)、`--name`(index) | add_index / index_to_column / rename_index |
| objective_process | `--method`(one_hot)、`--columns`(必填)、`--n_features`(16)、`--stat`(freq)、`--label` | one_hot / hash / stat（freq 频率、mean 目标均值需 label） |
| data_tranform | `--method`(必填)、`--columns`、`--dtype`、`--func`、`--threshold`、`--window`(3)、`--degree`(2) | boxcox/binarize/dtype/function(log,sqrt,abs,exp)/ma/polynomial |
| data_split | `--method`(row_split)、`--delimiter`、`--columns`、`--test_size`(0.2)、`--n_components`(2) | column_split/column_select/row_split/svd |
| dimension_reduction | `--method`(pca)、`--n_components`(2)、`--columns`、`--label` | pca / chi2（chi2 需 label 且特征非负） |
| sample | `--method`(random)、`--n`、`--frac`、`--label`、`--random_state`(42) | random/stratified/oversample/undersample |
| standardize_normalize | `--method`(z_score)、`--columns` | z_score/min_max/max_abs |
| discretization | `--method`(equal_width)、`--n_bins`(5)、`--columns` | equal_width/equal_freq/cluster(KMeans) |

## 示例

```bash
# 去重
python3 launcher.py --process_type drop_duplicates \
  --input /mnt/admin/pipeline/example/feature-process/duplicate_var.csv \
  --output /mnt/admin/output/dedup.csv

# 两表 hadamard 乘积
python3 launcher.py --process_type hadamard_multiply \
  --input a_hadamard.csv,b_hadamard.csv --output hadamard.csv

# 行拆分（输出为目录）
python3 launcher.py --process_type data_split --method row_split --test_size 0.2 \
  --input train.csv --output split_result/
```

示例数据：`myapp/example/pipeline/feature-process/`（平台首次登录同步到
`/mnt/<用户>/pipeline/example/feature-process/`）。
