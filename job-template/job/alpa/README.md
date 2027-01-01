# alpa 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/alpa:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [Alpa](https://github.com/alpa-projects/alpa) | 自动并行（数据/算子/流水线并行）训练与推理 | Apache-2.0 |
| [JAX](https://github.com/google/jax) | Alpa 底层计算框架 | Apache-2.0 |
| [Ray](https://github.com/ray-project/ray) | Alpa 集群调度与分布式运行时 | Apache-2.0 |
| [Volcano](https://github.com/volcano-sh/volcano) | Volcano Job CRD 与 gang 调度 | Apache-2.0 |

基础镜像为 NVIDIA CUDA 官方镜像，Alpa/JAX/Ray 由官方 PyPI 发布安装
（Alpa 官方最新 PyPI 版本为 0.2.3）。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`。
- 单一 `worker` Task，副本数 = `--num_worker`，`minAvailable = num_worker`。
- Volcano 注入 `VC_WORKER_HOSTS`（首节点可作为 Ray head）、`VC_TASK_INDEX` 等环境变量；
  Volcano 启用 `svc`/`ssh` 插件辅助节点间通信。
- 作业名形如 `alpa-<pipeline-name>-<4hex>`；状态 `Completed` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/alpa:20270101` | 否 | Worker 运行镜像（需含 JAX/Alpa/Ray） |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 train.py` | 是 | 启动命令（`alpa.init(cluster="ray")` 在脚本内调用；Ray head 地址取 `VC_WORKER_HOSTS` 首节点） |
| `--num_worker` | int | `2` | 否 | Worker 副本数（Ray 节点/训练节点数） |

## 使用注意

- 通行启动方式为 Ray 集群上运行 Alpa 脚本：`ray start --head` / `ray start --address=...`
  或用已有 Ray 集群的 `RAY_ADDRESS` 环境变量；平台模板只负责拉起同规格节点，
  节点内 Ray 进程编排写在 `--command` 对应脚本中。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
