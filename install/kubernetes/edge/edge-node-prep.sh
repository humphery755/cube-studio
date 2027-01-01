#!/usr/bin/env bash
# 边缘节点接入后检查与打标（keadm join 完成后在云端执行）
# 用法：./edge-node-prep.sh <边缘节点名>
set -euo pipefail

NODE="${1:?用法: $0 <边缘节点名>}"

# 1) CNI 插件：KubeEdge 边缘节点必须自带 loopback/bridge/host-local/portmap
for cni in loopback bridge host-local portmap; do
  if [ ! -e "/opt/cni/bin/${cni}" ]; then
    echo "缺少 CNI 插件: /opt/cni/bin/${cni}（请先在边缘节点安装 CNI plugins）" >&2
    exit 1
  fi
done

# 2) 场景标签（官方文档 05-边缘节点接入与项目组配置）
kubectl label node "$NODE" serving=true cpu=true org=edge notebook=true gpu=false --overwrite
# 3) edge 角色标签必须空值（见 fix_edge_label.sh 的坑说明）
kubectl label node "$NODE" node-role.kubernetes.io/edge= --overwrite
kubectl label node "$NODE" node-role.kubernetes.io/edge- --overwrite 2>/dev/null || true
kubectl label node "$NODE" node-role.kubernetes.io/edge= --overwrite
echo "边缘节点 $NODE 标签就绪"
