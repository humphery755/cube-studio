# vGPU exporter 部署清单（复用 HAMi，Apache-2.0）

平台 vGPU 方案为 HAMi（见 `docs/02-部署安装/GPU与异构算力/vGPU虚拟化.md`，资源名 `nvidia.com/vgpu`）。
HAMi 的 device-plugin monitor（`vgpu-hami-device-plugin-monitor`，端口 9394 `/metrics`，即 HAMi
`cmd/vGPUmonitor`）暴露的 vGPU 指标为 `vGPU_device_memory_usage_in_bytes` / `vGPU_device_memory_limit_in_bytes`
（labels：`podnamespace/podname/...`）；平台既有看板（`install/kubernetes/prometheus/grafana/dashboard/istio-service.json`）
与监控接口（`myapp/views/view_monitor.py`）使用的指标名是 `vGPUPodsDeviceAllocated`（bytes）与
`vGPUMemoryPercentage`（0~1，legend `{{podname}}`），因此用 Prometheus 原生 recording rules 做指标名适配
（不自研采集/exporter）。

## 组成

| 文件 | 用途 |
| --- | --- |
| `values-hami.yaml` | 官方 HAMi Helm chart（v2.8.0）values：`resourceName=nvidia.com/vgpu`、device-plugin monitor Service 打 Prometheus 抓取注解 |
| `servicemonitor.yaml` | ServiceMonitor：抓取 `kube-system` 下 HAMi device-plugin monitor Service 的 `/metrics`（端口 `monitorport`/9394） |
| `recording-rules.yaml` | PrometheusRule：`vGPU_device_memory_usage_in_bytes` → `vGPUPodsDeviceAllocated`，used/limit → `vGPUMemoryPercentage` |

## 部署

```bash
# 1) HAMi 官方 chart（values 覆盖见 values-hami.yaml）
helm repo add hami https://project-hami.github.io/HAMi
helm upgrade --install hami hami/hami -n kube-system -f values-hami.yaml

# 2) Prometheus 抓取 + 指标名适配
kubectl apply -f servicemonitor.yaml
kubectl apply -f recording-rules.yaml
```

> 若沿用文档里 `helm template` 渲染的 `vgpu.yaml`（HAMi 2.8.0）部署，同样给 `vgpu-hami-device-plugin-monitor`
> Service 打 `values-hami.yaml` 中的 `prometheus.io/*` 注解即可；ServiceMonitor 与 recording rules 一致。

## 环境受限说明（待环境）

本仓库环境没有 GPU/vGPU 节点与 HAMi 运行时，不伪造联调结果：指标名映射基于 HAMi v2.8.0 `cmd/vGPUmonitor/metrics.go`
实际暴露的 Desc 名称，真实抓取与看板渲染标注「待环境」。
