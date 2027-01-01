# megatron-lm 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/megatron-lm:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [Megatron-LM](https://github.com/NVIDIA/Megatron-LM) | 大模型训练框架 | BSD-3-Clause（NVIDIA） |
| [Kubeflow training-operator](https://github.com/kubeflow/training-operator) | MPIJob CRD（Launcher + Worker） | Apache-2.0 |
| [Open MPI](https://www.open-mpi.org/) | NGC 基础镜像内置 MPI 运行时 | BSD-3-Clause |

基础镜像为 NVIDIA NGC 官方 Megatron-LM 容器（含 OpenMPI/mpirun）。

## 调度形态

- 提交 Kubeflow `MPIJob`（`kubeflow.org/v1`，`plural: mpijobs`）。
- Launcher 1 个执行 `mpirun -np <num_worker> ... <command>`，Worker `num_worker` 个初始
  `sleep infinity` 等待 mpirun 下发进程；GPU/RDMA 配额挂在 Worker 上。
- 作业名形如 `megatron-lm-<pipeline-name>-<4hex>`；状态 `Succeeded` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/megatron-lm:20270101` | 否 | Launcher/Worker 运行镜像（需含 `mpirun` 与 Megatron-LM） |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 pretrain_gpt.py` | 是 | mpirun 拉起的训练命令 |
| `--num_worker` | int | `2` | 否 | Worker 副本数，同时作为 `mpirun -np` 的进程总数 |

## 使用注意

- 与 `megatron` 模板的区别：`megatron` 走 Volcano Job + `--cluster` 多角色规格；
  `megatron-lm` 保留旧模板的 `--work_images/--working_dir/--command/--num_worker` 四参数形态，
  走 Kubeflow MPIJob。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
