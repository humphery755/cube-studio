# 边缘集群（KubeEdge）接入清单（L31-1 / 用户 2027-01-01 改判实现）

平台侧已支持 `CLUSTERS[<name>]['CLUSTER_TYPE'] = 'edge'` 与 `ENABLE_EDGE_K8S=True`
（notebook 代理 IP 走 `SERVICE_EXTERNAL_IP` 分支，见 `myapp/models/model_notebook.py`）。
云边本体使用开源 **KubeEdge**（Apache-2.0），本目录只放接入清单与坑修复脚本，不重造边缘运行时。

## 接入顺序（对齐官方文档「边缘集群部署-KubeEdge」）

1. 云端 K8s：apiserver 证书需含公网 IP（`kubeadm --apiserver-cert-extra-sans=<公网IP>`），
   开放 6443、10000-10004、2049/111/20048；云节点打标签
   `train=true cpu=true org=public notebook=true service=true gpu=false`；NFS exports 写 `*`。
2. 部署 `cloudcore.yaml`（kubeedge 命名空间，开启 `edgeStream.enable: true`，供 `kubectl logs/exec` 到边缘节点）。
3. 边缘节点 `keadm join` 后确认 CNI 插件 `loopback/bridge/host-local/portmap` 就位；
   标签：`serving=true cpu=true org=edge notebook=true gpu=false` 与 `node-role.kubernetes.io/edge`（**必须为空值**）。
4. 云端 `kube-proxy` configmap 的 server 改为公网 IP；对象存储（s3）endpoint 需公网可达（workflow-controller 的 `artifactRepository` s3 endpoint 配公网地址）。
5. 平台侧：集群管理登记该集群并把 `cluster_type` 选 `edge`，项目组 `SERVICE_EXTERNAL_IP` 填边缘内网 IP（任务自动落 `serving=true`）。

## 最大坑：`node-role.kubernetes.io/edge=true`

KubeEdge 要求 `node-role.kubernetes.io/edge` 为空字符串；打成 `=true` 会导致边缘 Pod 全部被静默丢弃。
用 `fix_edge_label.sh` 修复（打空值标签并重启 cloudcore）。
