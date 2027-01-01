# mpi 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/mpi:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [MPICH](https://www.mpich.org/) | MPI 实现（Ubuntu 官方 apt 包 `mpich`） | MIT-style（MPICH license） |
| [Kubeflow training-operator](https://github.com/kubeflow/training-operator) | MPIJob CRD（Launcher + Worker） | Apache-2.0 |
| [Open MPI](https://www.open-mpi.org/) | 可选替代实现（用户自定义镜像） | BSD-3-Clause |

## 调度形态

- 提交 Kubeflow `MPIJob`（`kubeflow.org/v1`，`plural: mpijobs`）。
- **Launcher** 1 个：执行 `mpirun -np <num_worker> --allow-run-as-root -bind-to none -map-by slot
  -x LD_LIBRARY_PATH -x PATH -mca pml ob1 -mca btl ^openib <command>`。
- **Worker** `num_worker` 个：容器初始长时间 `sleep infinity`，由 Launcher 的 mpirun 下发训练进程；
  GPU/RDMA 配额挂在 Worker 上，Launcher 只占 CPU/内存。
- 作业名形如 `mpijob-<pipeline-name>-<4hex>`；状态 `Succeeded` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/mpi:20270101` | 否 | Launcher/Worker 运行镜像（需包含 `mpirun` 与目标训练框架） |
| `--working_dir` | str | `/mnt/admin` | 是 | 启动目录 |
| `--command` | str | `python /examples/tensorflow2_mnist.py` | 是 | mpirun 拉起的训练命令（按 shell 词法切分后追加到 mpirun 参数后） |
| `--num_worker` | int | `2` | 否 | Worker 副本数，同时作为 `mpirun -np` 的进程总数 |

## 使用注意

- 命令中不要写死 Node IP/Pod 名，集群拓扑由 MPIJob 的 Launcher/Worker 组网提供。
- Horovod 训练只需在 `--command` 中调用 `horovodrun` 或直接运行 hvd 初始化脚本（每 Worker 进程数
  通过 `--num_worker` 与 mpirun `-np` 对齐）。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
