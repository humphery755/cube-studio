# 数据大屏后端：Apache Superset（Apache-2.0）

数据大屏（DOC-27）用 **Apache Superset** 承载图表与布局：平台 `/dashboard/api/layout` 返回分组/行/列布局，
`/dashboard/api/widget/<widget_id>` 按当前用户签发 guest token（`POST /api/v1/security/guest_token/`），
其中 `rls` 规则由 `myapp/utils/py/py_dashboard.py:build_scope` 按 `g.user` 计算（管理员无过滤；普通用户按
本人用户名 / 已加入项目组裁剪行数据）。前端 `pages/Dashboard` 用 `@superset-ui/embedded-sdk` 挂 iframe。

> 为什么不是 Grafana：Grafana（已部署于 `install/kubernetes/prometheus/grafana`，AGPL-3.0）用于基础设施监控，
> OSS 版没有行级安全，无法按平台用户裁剪运营数据行；Superset 原生支持 guest token + RLS。

## 1. 安装 Superset（官方 Helm chart）

```bash
helm repo add superset https://apache.github.io/superset
helm repo update
kubectl create namespace superset

# 先改 values.yaml 里的密钥 / CUBE_HOST_ORIGIN / 数据库密码
helm upgrade --install superset superset/superset \
  -n superset -f values.yaml \
  --set-file configOverrides.cube_studio=./superset_config.py
```

`superset_config.py` 打开 `EMBEDDED_SUPERSET`、设置 guest token 签名密钥/有效期/CORS；Chart 自带
`bootstrapScript` 会执行 `superset db upgrade` 等原因。

创建管理员账号：

```bash
kubectl exec -n superset deploy/superset -- \
  superset fab create-admin --username admin --firstname admin --lastname admin \
  --email admin@example.com --password '<admin-password>'
```

## 2. 初始化看板（bootstrap_dashboard.py）

脚本用 Superset REST API 幂等创建：平台 MySQL 数据源 → 7 个数据集（平台表）→ 每个 widget 仪表盘与图表 →
`POST /api/v1/dashboard/<id>/embedded` 开启嵌入并拿到嵌入 uuid。

```bash
python3 bootstrap_dashboard.py \
  --superset-url http://127.0.0.1:8088 \
  --username admin --password '<admin-password>' \
  --platform-db-uri 'mysql+pymysql://<ro-user>:<ro-pass>@<mysql-host>:3306/<db>?charset=utf8mb4' \
  --allowed-origin 'https://<platform-host>' \
  --output superset_dashboards.json
```

脚本输出 `SUPERSET_DASHBOARDS`（widget_id → 嵌入仪表盘 uuid）与 `SUPERSET_DATASET_IDS`（表名 → 数据集 id），
把 JSON 填入平台 `config.py`（接线清单）：

```python
SUPERSET_URL = 'http://superset.superset.svc:8088'
SUPERSET_USERNAME = 'admin'          # guest token 签发用的服务账号
SUPERSET_PASSWORD = '<password>'
SUPERSET_DASHBOARDS = { 'workflow_stats': '<embedded-uuid>', ... }
SUPERSET_DATASET_IDS = { 'workflow': 1, ... }   # 可选：配了则 rls 规则带 dataset 作用域
```

## 3. 嵌入配置与权限

* 每个仪表盘通过 `POST /api/v1/dashboard/<id>/embedded` 设置 `allowed_domains`（平台前端 origin）。
* guest 用户权限来自 `GUEST_ROLE_NAME`（默认 `Public`）：不要给该角色 `can explore`（会暴露编辑入口）。
* `rls` 在 guest token 中下发：管理员 `rls=[]`；普通用户按数据集给 `clause`（`username = '...'` 或
  `project_id IN (...)`）；`dataset` 表的可见性沿用 `owner LIKE '%<user>%' OR owner LIKE '%*%'`。
* Superset 不可达/未配置时 `/dashboard/api/widget/<id>` 显式报错（不返回空组件）。

## 4. 环境受限说明（待环境）

本目录交付的是部署配置与 REST 初始化脚本；本仓库环境没有运行中的 Superset 实例，脚本对真实 Superset 的
联调（图表参数 `params` 的具体 viz_type 字段、`position_json` 渲染）标注「待环境」，平台侧用 mock 单测覆盖
请求构造与错误上抛。
