# Marquez（OpenLineage 血缘后端）部署清单

数据血缘（DOC-15）用 **OpenLineage**（Apache-2.0，事件标准）上报事件，**Marquez**（Apache-2.0）存储/查询血缘图。
平台侧 `myapp/views/view_blood.py` 是对 Marquez REST API 的适配层（响应结构按文档 B 节），
事件构建/上报见 `myapp/utils/blood.py`（`build_events` / `emit_lineage_events`）。

## 1. 部署

Marquez 官方 Helm chart 在仓库 `chart/` 目录（chart 版本 0.50.0），数据库用同目录 `postgres.yaml`：

```bash
kubectl create namespace marquez
kubectl apply -f postgres.yaml -n marquez

git clone --depth 1 --branch 0.50.0 https://github.com/MarquezProject/marquez.git /tmp/marquez
helm install marquez /tmp/marquez/chart -n marquez -f values.yaml
```

服务地址：`http://marquez.marquez.svc.cluster.local:5000`（API `/api/v1/*`），
Web UI（chart `web.enabled`，镜像 `marquezproject/marquez-web:0.50.0`）端口 3000。

## 2. 平台配置（接线清单）

```python
MARQUEZ_URL = 'http://marquez.marquez.svc:5000'
MARQUEZ_TIMEOUT = 10
BLOOD_NAMESPACE = 'cube-studio'        # 可选，默认 cube-studio
BLOOD_DEFAULT_NODE = 'table_ods_user_log'  # 可选，未命中时的默认焦点节点关键字
```

## 3. 上报血缘事件

事件由平台库内实体实时构建（`myapp/utils/blood.py:build_events`）：

| 实体 | OpenLineage 作业 | 输入 | 输出 |
| --- | --- | --- | --- |
| SQLLab 查询 | `sqllab.<id>` | SQL FROM/JOIN 表 | 保存的数据集（path `/sqllab/result/<id>.csv`） |
| ETL 任务（父作业 `etl_pipeline.<id>`） | `etl_task.<id>` | SQL 读表 | SQL 写表 / `tableName` 目标表 / 指标（`metadata_metric.task_id`） |
| 训练任务（父作业 `pipeline.<id>`） | `task.<id>` | 引用的数据集（`--name`/`--dataset`） | 注册的模型（`model-register`） |
| 推理服务部署 | `inference_deploy.<id>` | 模型 | 推理服务 |
| 库表/指标/维表/数据集/模型/推理服务 | — | — | DatasetEvent 实体注册 |

触发方式：`POST /blood/sync`（仅管理员；接线后可由定时任务周期调用，如 celery beat 每日/每小时一次）。
事件全部 POST 到 `{MARQUEZ_URL}/api/v1/lineage`，任一条非 200 显式抛错。

## 4. 环境受限说明（待环境）

本仓库无运行中的 Marquez 实例，平台侧用 mock 单测覆盖事件结构、客户端请求与错误上抛；真实 Marquez 收录
（DatasetEvent、ParentRunFacet 父子作业、跨命名空间数据集）联调标注「待环境」。
