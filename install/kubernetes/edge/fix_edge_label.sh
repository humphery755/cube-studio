#!/usr/bin/env bash
# 修复边缘节点 node-role.kubernetes.io/edge 标签：KubeEdge 要求该标签为空值，
# 打成 =true 会导致边缘 Pod 被静默丢弃（见 README 与官方文档「06-验证与最大坑-label硬编码」）。
# 用法：./fix_edge_label.sh <边缘节点名>
set -euo pipefail

NODE="${1:?用法: $0 <边缘节点名>}"

kubectl label node "$NODE" node-role.kubernetes.io/edge- --overwrite
kubectl label node "$NODE" node-role.kubernetes.io/edge= --overwrite

VALUE=$(kubectl get node "$NODE" -o jsonpath='{.metadata.labels.node-role\.kubernetes\.io/edge}')
if [ -n "$VALUE" ]; then
  echo "标签修复失败: node-role.kubernetes.io/edge=$VALUE（必须为空）" >&2
  exit 1
fi
echo "node-role.kubernetes.io/edge 已置空，重启 cloudcore 使边缘连接重新同步..."
kubectl -n kubeedge rollout restart deployment/cloudcore
