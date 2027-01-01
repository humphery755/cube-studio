# deepspeed 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/deepspeed:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [DeepSpeed](https://github.com/deepspeedai/DeepSpeed) | ZeRO 数据/模型并行训练引擎 | Apache-2.0 |
| [Volcano](https://github.com/volcano-sh/volcano) | Volcano Job CRD 与 gang 调度 | Apache-2.0 |

基础镜像为 NVIDIA NGC 官方 PyTorch 容器，DeepSpeed 由官方 PyPI 包安装；
本算子只做平台参数到 Volcano Job 的胶水。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`。
- 单一 `worker` Task，副本数 = `--num_worker`，`minAvailable = num_worker`。
- Volcano 注入 `VC_WORKER_HOSTS`、`VC_WORKER_NUM`、`VC_TASK_INDEX`、`VC_TASK_ROLE`；
  多机 DeepSpeed 命令可据此生成 hostfile / 启动 sshd。
- 状态 `Completed` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--image` | str | `ccr.ccs.tencentyun.com/cube-studio/deepspeed:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 mnist.py` | 是 | 训练启动命令（如 `deepspeed --num_gpus=$GPU_NUM train.py --deepspeed ds_config.json`；多机在命令内生成 hostfile） |
| `--num_worker` | int | `3` | 否 | 分布式 Worker 数量（每节点一个 Worker） |

## 使用注意

- 多机训练若使用 DeepSpeed 的 SSH launcher，镜像内需装 `openssh-server` 并在 `--command`
  中先拉起 sshd 再执行 `deepspeed`，hostfile 从 `VC_WORKER_HOSTS` 生成。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
