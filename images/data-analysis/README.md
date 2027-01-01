# data-analysis-runner（数据分析任务流运行镜像）

CubeStudio 内置数据分析引擎（`workflow=data_analysis`）与 ETL 内置引擎（`workflow=etl`）的
运行镜像。平台后端在提交任务流时（`myapp/utils/k8s_data_analysis.py`）：

1. 把 `pipeline.dag_json` + `pipeline.config` 写进 K8s ConfigMap（`dag.json` / `pipeline_config.json`）；
2. 创建 K8s Job：ConfigMap 只读挂载到 `/etc/dag/`，hostPath 挂载到 `/pipeline_results/`；
3. 启动命令：`python /app/runner.py /etc/dag/dag.json`（`etl` 引擎为 `python /app/etl_runner.py /etc/dag/dag.json`）。

## 目录结构

```
Dockerfile / build.sh / requirements.txt / README.md
app/
├── runner.py             # data_analysis 入口：解析 dag.json → 拓扑排序 → 调用算子 → 写预览/进度/日志
├── etl_runner.py         # etl 入口：shell / SQL / 绑定透传
├── ctx.py                # Context：变量替换（${YYYYMMDD} 等）、preview/progress/日志/告警落盘
├── preview.py            # 预览序列化（DataFrame head + dtypes + shape）
└── operators/
    ├── __init__.py       # OPERATOR_REGISTRY（47 个算子）+ OPERATOR_GROUPS + get_operator
    ├── _utils.py         # DuckDB / pandas 公共适配
    ├── ingest.py         # 8 个数据接入算子
    ├── row_ops.py        # 7 个行操作算子
    ├── col_ops.py        # 7 个列操作算子
    ├── agg_join.py       # 6 个聚合/关联算子
    ├── window_ops.py     # 4 个窗口算子
    ├── feature.py        # 4 个特征算子
    ├── ml.py             # 4 个机器学习算子
    ├── control.py        # 3 个流程控制算子
    ├── platform.py       # 2 个平台数据集算子
    ├── result.py         # 1 个结果告警算子
    └── custom.py         # 1 个自定义 Python 算子
tests/                    # 纯 Python unittest（注册表 / 模板 / 算子冒烟 / runner）
```

## 构建镜像

```bash
./build.sh                  # 默认 HUBHOST=ccr.ccs.tencentyun.com/cube-studio，TAG=20270101，PUSH=1
HUBHOST=registry.local PUSH=0 ./build.sh
# 或直接多架构构建：
docker buildx build --platform linux/amd64,linux/arm64 \
  -t ccr.ccs.tencentyun.com/cube-studio/data-analysis-runner:20270101 . --push
```

后端可用 `config.py` 的 `DATA_ANALYSIS_IMAGE` 或同名环境变量覆盖默认镜像地址。

## 运行约定

| 路径 / 变量 | 说明 |
| --- | --- |
| `/etc/dag/dag.json` | ConfigMap 挂载，节点结构：key=任务名，`template` / `task-config` / `upstream` / `task_id` |
| `/etc/dag/pipeline_config.json` | ConfigMap 挂载，任务流公共配置（可选，缺省 `{}`） |
| `/pipeline_results/<pipeline_id>/<run_id>/<task_id>/preview.json` | 每个节点的结果预览（`head(50)` + dtypes + shape） |
| `/pipeline_results/<pipeline_id>/<run_id>/<task_id>/node.log` | 节点日志 |
| `/pipeline_results/<pipeline_id>/<run_id>/progress.json` | 各节点状态（pending/running/success/failed） |
| `/pipeline_results/<pipeline_id>/<run_id>/alerts.jsonl` | `result_alert` 写入的告警记录 |
| 环境变量 | `PIPELINE_ID` / `PIPELINE_NAME` / `RUN_ID` / `CREATOR` / `PROJECT_NAME` / `NOW_TS` |

`NOW_TS`（unix 秒或 `YYYY-MM-DD HH:MM:SS`）用于 `${YYYY}` / `${YYYYMM}` / `${YYYYMMDD}` /
`${YYYYMMDDHH}` 变量替换；另有 `${RUN_ID}` / `${PIPELINE_ID}` / `${PIPELINE_NAME}` /
`${CREATOR}` / `${PROJECT_NAME}`。`PIPELINE_RESULTS_ROOT` 可覆盖 `/pipeline_results`（仅测试用）。

## 47 个算子清单（key / 中文名 / 分组 / 依赖 OSS / 参数）

| key | 中文名 | 分组 | 依赖 OSS | 参数 |
| --- | --- | --- | --- | --- |
| csv_read | 读取CSV文件 | ingest | DuckDB | path, delimiter, header |
| excel_read | 读取Excel文件 | ingest | pandas+openpyxl | path, sheet_name |
| json_read | 读取JSON文件 | ingest | DuckDB | path |
| parquet_read | 读取Parquet文件 | ingest | DuckDB | path |
| mysql_query | MySQL查询 | ingest | SQLAlchemy+pymysql | host, port, user, password, database, sql |
| postgres_query | PostgreSQL查询 | ingest | SQLAlchemy+psycopg2 | host, port, user, password, database, sql |
| hive_query | Hive查询 | ingest | pyhive | host, port, username, database, sql |
| http_api_fetch | HTTP接口取数 | ingest | requests | url, method, headers, params, body, timeout, data_path |
| filter_rows | 条件过滤 | row_ops | pandas | condition |
| sample_rows | 随机采样 | row_ops | pandas | n, frac, seed |
| drop_duplicates | 去重 | row_ops | pandas | subset, keep |
| sort_rows | 排序 | row_ops | pandas | by, ascending |
| limit_rows | 取前N行 | row_ops | pandas | n |
| drop_null_rows | 删除空值行 | row_ops | pandas | subset, how |
| explode_column | 展开数组列 | row_ops | pandas | column |
| select_columns | 选择列 | col_ops | pandas | columns |
| drop_columns | 删除列 | col_ops | pandas | columns |
| rename_columns | 重命名列 | col_ops | pandas | mapping |
| add_column | 派生列 | col_ops | pandas | name, expression |
| cast_types | 类型转换 | col_ops | pandas | column, dtype |
| fill_missing | 缺失值填充 | col_ops | pandas | columns, method, value |
| string_transform | 字符串变换 | col_ops | pandas | column, operation, arg1, arg2 |
| group_aggregate | 分组聚合 | agg_join | DuckDB | group_cols, aggregations |
| pivot_table | 透视表 | agg_join | pandas | index, columns, values, aggfunc |
| join_tables | 多表关联 | agg_join | DuckDB | left_col, right_col, join_type, right_node |
| union_tables | 纵向合并 | agg_join | DuckDB | mode |
| melt_table | 宽表转长表 | agg_join | pandas | id_vars, value_vars, var_name, value_name |
| crosstab_table | 交叉表 | agg_join | pandas | index, columns, values, aggfunc |
| window_rank | 窗口排名 | window_ops | DuckDB | partition_by, order_by, method, output_col |
| window_cumsum | 累计求和 | window_ops | DuckDB | value_col, partition_by, order_by, output_col |
| window_lag_lead | 前后偏移 | window_ops | DuckDB | column, direction, offset, partition_by, order_by, output_col |
| window_rolling_mean | 滑动平均 | window_ops | DuckDB | column, window_size, partition_by, order_by, output_col |
| one_hot_encode | 独热编码 | feature | scikit-learn | columns, drop_first |
| label_encode | 标签编码 | feature | scikit-learn | columns |
| discretize_bins | 连续值分箱 | feature | scikit-learn | column, n_bins, strategy, output_col |
| standard_scale | 标准化 | feature | scikit-learn | columns |
| train_test_split | 数据集切分 | ml | scikit-learn | test_size, random_state |
| linear_regression | 线性回归 | ml | scikit-learn | target, features, fit_intercept |
| random_forest_classifier | 随机森林分类 | ml | scikit-learn | target, features, n_estimators, max_depth, random_state |
| kmeans_cluster | KMeans聚类 | ml | scikit-learn | columns, n_clusters, random_state, output_col |
| branch_filter | 条件分流 | control | pandas | condition, output |
| assert_rows | 行数断言 | control | 标准库 | min_rows, max_rows |
| wait_delay | 延迟等待 | control | 标准库 | seconds |
| platform_dataset_read | 读取平台数据集 | platform | DuckDB | path, format, delimiter |
| platform_dataset_write | 写出平台数据集 | platform | pandas | path, format |
| result_alert | 结果告警 | result | 标准库 | level, message, user, task_id |
| custom_python | 自定义Python脚本 | custom | 标准库 | code |

合计 47 个算子（8+7+7+6+4+4+4+3+2+1+1）。未注册模板名运行时抛 `未知算子: <key>`。

## 开源选型

| 子功能 | 候选 OSS（许可证） | 选定 | 集成方式 |
| --- | --- | --- | --- |
| 文件读取 / 聚合 / 关联 / 窗口 SQL | DuckDB（MIT）、Polars（MIT） | DuckDB | `read_csv_auto`/`read_json_auto`/`read_parquet`、注册 DataFrame 后执行 SQL |
| 行/列处理 / 透视 / 变形 | pandas（BSD）、Polars（MIT） | pandas | 直接调用 `query`/`sort_values`/`pivot_table`/`melt`/`crosstab` |
| 特征工程 / 机器学习 | scikit-learn（BSD） | scikit-learn | `OneHotEncoder`/`OrdinalEncoder`/`KBinsDiscretizer`/`StandardScaler`/`LinearRegression`/`RandomForestClassifier`/`KMeans` |
| 数据库连接 | SQLAlchemy（MIT）、PyHive（Apache-2.0） | SQLAlchemy / PyHive | MySQL/PostgreSQL 走 SQLAlchemy URL，Hive 走 HiveServer2 |
| Excel | openpyxl（MIT）、pyexcel（BSD） | pandas+openpyxl | `read_excel`/`to_csv` |
| HTTP | requests（Apache-2.0） | requests | JSON → DataFrame |

## 算子二次开发

1. 在 `app/operators/<group>.py` 新增函数，签名 `(ctx, upstream, **params)`；
2. 在 `app/operators/__init__.py` 的 `OPERATOR_REGISTRY` 注册 key；
3. 在 `myapp/views/view_etl_pipeline_data_analysis.py` 的 `OPERATOR_SPECS` 添加 UI 模板（与 key 一致）。

## 测试

```bash
.venv/bin/python images/data-analysis/tests/test_registry.py
.venv/bin/python images/data-analysis/tests/test_operators_smoke.py
.venv/bin/python images/data-analysis/tests/test_runner.py
```

测试为纯 Python unittest；依赖 DuckDB 的算子在未安装 duckdb 的环境自动 skip（并注明原因），
行/列/特征/机器学习算子使用本机 pandas / scikit-learn 真实执行冒烟。
