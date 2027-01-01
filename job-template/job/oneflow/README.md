# oneflow 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/oneflow:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [OneFlow](https://github.com/Oneflow-Inc/oneflow) | 分布式深度学习框架 | Apache-2.0 |
| [Kubeflow training-operator](https://github.com/kubeflow/training-operator) | PyTorchJob CRD（Master/Worker 调度载体） | Apache-2.0 |

基础镜像为 OneFlow 官方镜像 `oneflowinc/oneflow:0.9.1.dev20240203-cuda11.8`；
训练进程组网由 OneFlow 本体（`oneflow.distributed.launch` / `oneflow.env`）完成。

## 调度形态

- 提交 Kubeflow `PyTorchJob`（`kubeflow.org/v1`，`plural: pytorchjobs`），借用其 Master/Worker
  组网与 Pod 环境变量（`MASTER_ADDR`、`MASTER_PORT`、`RANK`、`WORLD_SIZE`）。
- Master 1 个 + Worker `num_worker - 1` 个（Master 计入一个 worker）。
- 作业名形如 `oneflow-<pipeline-name>-<4hex>`；状态 `Succeeded` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/oneflow:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 train.py` | 是 | 训练启动命令（可用 `python3 -m oneflow.distributed.launch --nnodes=$WORLD_SIZE --node_rank=$RANK --master_addr=$MASTER_ADDR --master_port=$MASTER_PORT --nproc_per_node=$GPU_NUM train.py`） |
| `--num_worker` | int | `2` | 否 | 分布式 Worker 总数（Master 计入其中一个 worker） |

## 使用注意

- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
- OneFlow 官方镜像为 CUDA 11.8 版本；如需其他 CUDA/Python 组合可用 `--work_images` 替换。
