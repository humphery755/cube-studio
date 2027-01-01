# megatron 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/megatron:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [Megatron-LM](https://github.com/NVIDIA/Megatron-LM) | 大模型张量/流水线并行训练框架 | BSD-3-Clause（NVIDIA） |
| [Volcano](https://github.com/volcano-sh/volcano) | Volcano Job CRD 与 gang 调度 | Apache-2.0 |

基础镜像为 NVIDIA NGC 官方 Megatron-LM 容器（`nvcr.io/nvidia/megatron-lm:24.09`），
本算子只做平台参数到 Volcano Job 的胶水。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`。
- `--cluster` 按行声明角色规格（每行 `角色=数量` 或 `角色:数量`），每个角色生成一个 Volcano
  Task，容器内注入 `VC_TASK_ROLE`（以及 Volcano 自带的 `VC_TASK_INDEX`/`VC_WORKER_HOSTS` 等）。
- `minAvailable` 为所有角色副本数之和，保证整组 gang 调度。
- 状态 `Completed` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--image` | str | `ccr.ccs.tencentyun.com/cube-studio/megatron:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 mnist.py` | 是 | 训练启动命令（可用 `$VC_TASK_ROLE`、`$VC_TASK_INDEX` 区分角色与序号） |
| `--cluster` | str | `worker=3` | 否 | 按行角色规格，如 `master=1\nworker=3` |

## 使用注意

- 多机启动建议按角色只让一个角色执行 `torchrun`/训练入口（参考
  `myapp/example/pipeline/megatron/start.sh` 中 `VC_TASK_ROLE`/`VC_WORKER_HOSTS` 的用法）。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按申请配额声明 GPU/RDMA 资源。
