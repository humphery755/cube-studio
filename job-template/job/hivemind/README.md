# hivemind 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/hivemind:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [Hivemind](https://github.com/learning-at-home/hivemind) | 去中心化 DHT / 分布式优化器与MoE训练 | MIT |
| [PyTorch](https://github.com/pytorch/pytorch) | 训练框架本体 | BSD-3-Clause |
| [Kubeflow training-operator](https://github.com/kubeflow/training-operator) | PyTorchJob CRD（Master/Worker） | Apache-2.0 |

基础镜像为 PyTorch 官方镜像，Hivemind 由官方 PyPI 包安装。

## 调度形态

- 提交 Kubeflow `PyTorchJob`（`kubeflow.org/v1`，`plural: pytorchjobs`）。
- Master 1 个 + Worker `num_worker - 1` 个（Master 计入一个 worker），
  Pod 由 training-operator 注入 `MASTER_ADDR`、`MASTER_PORT`、`RANK`、`WORLD_SIZE`。
- 作业名形如 `hivemind-<pipeline-name>-<4hex>`；状态 `Succeeded` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/hivemind:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 train.py` | 是 | 启动命令（Hivemind `initial_peers` 从 `MASTER_ADDR`/`RANK` 等环境变量组装） |
| `--num_worker` | int | `2` | 否 | 分布式 Worker 总数（Master 计入其中一个 worker） |

## 使用注意

- Hivemind 官方启动方式为 `torchrun --nnodes=... --nproc-per-node=... --node_rank=...
  --master_addr=... --master_port=... run_train.py`，`--command` 可直接使用这些环境变量。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
