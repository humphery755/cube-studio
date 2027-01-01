# colossalai 分布式训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/colossalai:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [Colossal-AI](https://github.com/hpcaitech/ColossalAI) | 大模型分布式训练框架（张量/流水线/ZeRO 并行） | Apache-2.0 |
| [Volcano](https://github.com/volcano-sh/volcano) | Volcano Job CRD 与 gang 调度 | Apache-2.0 |

基础镜像为 Colossal-AI 官方镜像 `hpcaitech/colossalai:0.6.0`。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`，
  `minAvailable = num_worker`。作业名形如 `colossalai-<pipeline-name>-<4hex>`。
- 单一 `worker` Task，副本数 = `--num_worker`。
- 状态 `Completed` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/colossalai:20270101` | 否 | Worker 运行镜像（注意参数名为 `--work_images`） |
| `--working_dir` | str | `/mnt/admin/pipeline/example/colossalai/` | 是 | 启动目录 |
| `--command` | str | `bash start.sh` | 是 | 启动命令（`colossalai.launch`/`launch_from_torch` 在脚本内完成进程组初始化） |
| `--num_worker` | int | `2` | 否 | 分布式 Worker 数量 |

## 使用注意

- 命令中不要写死 Pod IP，节点发现使用 Volcano 注入的 `VC_WORKER_HOSTS`/`VC_TASK_INDEX`。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
