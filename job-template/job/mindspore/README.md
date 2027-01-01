# mindspore 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/mindspore:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [MindSpore](https://github.com/mindspore-ai/mindspore) | 训练框架本体（`msrun`/分布式集合通信） | Apache-2.0 |
| [Volcano](https://github.com/volcano-sh/volcano) | K8s 批调度器与 Volcano Job CRD（gang 调度） | Apache-2.0 |

本算子只做「解析平台参数 → 组装/提交 Volcano Job → stern 汇聚日志与状态轮询」胶水，
分布式训练与进程组网全部由 MindSpore 本体完成。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`、
  `minAvailable = num_worker`（一次性调齐全部 worker）。
- 作业名形如 `msjob-<pipeline-name>-<4hex>`。
- Volcano 为每个 Worker Pod 注入 `VC_WORKER_NUM`、`VC_TASK_INDEX`、`VC_TASK_ROLE`、
  `VC_WORKER_HOSTS` 等环境变量，训练命令据此完成 `msrun` 组网。
- 状态为 `Completed` 视为成功（退出码 0），`Failed/Aborted/Terminated` 非 0 退出。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--image` | str | `ccr.ccs.tencentyun.com/cube-studio/mindspore:20270101` | 否 | Worker 运行镜像，可换成包含 MindSpore GPU/Ascend 版本的镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 训练命令的启动目录 |
| `--command` | str | `python3 mnist.py` | 是 | 训练启动命令（如 `msrun --worker_num=${VC_WORKER_NUM} --local_worker_num=$GPU_NUM --node_rank=${VC_TASK_INDEX} --master_addr=$(echo $VC_WORKER_HOSTS | cut -d, -f1) --master_port=8118 --join=true train.py`） |
| `--num_worker` | int | `3` | 否 | 分布式 Worker 数量，需与 MindSpore `rank_size`/`device_num` 一致 |

## 使用注意

- 命令中不要写死 Pod IP/主机名，节点发现使用 Volcano 注入的 `VC_WORKER_HOSTS`/`VC_TASK_INDEX`。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`；无 GPU 时注入 `NVIDIA_VISIBLE_DEVICES=none`；
  申请 RDMA 时自动声明 RDMA 资源并追加 `IPC_LOCK` capability。
- 本算子镜像内安装的是 PyPI CPU 版 MindSpore；GPU/Ascend 训练请在 UI 里把 `--image`
  指向对应的 MindSpore 官方镜像（已含 kubernetes/stern 或用本镜像作为基线加装）。
