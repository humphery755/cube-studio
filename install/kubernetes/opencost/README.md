# OpenCost 计量与成本分摊（WP-B1）

平台计量计费不自研采集/计价：成本分摊由 [OpenCost](https://opencost.io)（CNCF，Apache-2.0）承担，
平台侧只做 API 适配（`myapp/utils/billing/opencost.py`、`metering.py`）与视图（`myapp/views/view_pod.py`）。

## 部署

前置：集群内已有 Prometheus（仓库 `install/kubernetes/prometheus/`，默认 `monitoring` 命名空间
`prometheus-k8s:9090`；kube-state-metrics / cAdvisor 指标由 Prometheus 采集）。

### 方式一：官方 Helm chart（推荐）

```bash
helm repo add opencost https://opencost.github.io/opencost-helm-chart
helm install opencost opencost/opencost -n opencost --create-namespace \
  --set opencost.prometheus.external.enabled=true \
  --set opencost.prometheus.external.url=http://prometheus-k8s.monitoring:9090 \
  --set opencost.customPricing.enabled=true \
  --set opencost.customPricing.provider=custom \
  --set opencost.customPricing.costModel.CPU=0.075 \
  --set opencost.customPricing.costModel.RAM=0.035 \
  --set opencost.customPricing.costModel.GPU=16 \
  --set opencost.customPricing.costModel.storage=0
```

### 方式二：无 Helm 时

```bash
kubectl apply -f install/kubernetes/opencost/opencost.yaml
# 按集群实际修改 PROMETHEUS_SERVER_ENDPOINT
```

清单包含：Namespace `opencost`、SA/ClusterRole/Binding（只读 pod/node/pvc 等）、
custom pricing ConfigMap `custom-pricing-model`（CPU 0.075 / RAM 0.035 / GPU 16 / storage 0，
与平台文档「计量计费」默认口径一致，改价只改此 ConfigMap 后重启 opencost Pod）、
Deployment/Service（API 端口 9003）。

## 平台配置（config.py / 环境变量）

| 键 | 说明 |
| --- | --- |
| `OPENCOST_API_URL` | OpenCost API 地址，如 `http://opencost.opencost.svc:9003`；未配置时配额历史校验/计量页显式报错 |
| `OPENCOST_API_TOKEN` | 可选 Bearer Token（清单未启用鉴权，留空即可） |

## 平台消费点

- `GET /pod_modelview/api/`（`view_pod.py`）：OpenCost `/allocation?aggregate=cluster,namespace,pod` 只读适配，
  按 `?window=`（默认 `today`，支持 OpenCost 窗口语法）查询；非 admin 仅本人 pod。
- `task.day_bill`（每日 03:10）：按自然日（东八区）查询 OpenCost pod allocation 生成日结账单 `Bill`（`expand.bill_type=day_bill`）。
- `billing.quota_scenes.check_scene_quota`：历史任务总和经 `metering.month_usage`（OpenCost 本自然月资源小时）校验。

## 边界

- OpenCost 与 Prometheus 属外部组件，本仓库交付清单 + 客户端 + mock 单测；未在无集群环境联调。
- pod 归属用户/项目依赖平台写入的 pod 标签（`user`/`username`/`run-username`/`pipeline-username`、
  `project`/`org`）；无归属标签的 allocation 计入平台总成本但不计入个人账单。
