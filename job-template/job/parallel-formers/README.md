# parallel-formers 分布式推理/训练算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/parallel-formers:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [ParallelFormers](https://github.com/tunib-ai/ParallelFormers) | 基于 transformers 的多 GPU 张量并行模型切分 | Apache-2.0 |
| [transformers](https://github.com/huggingface/transformers) | 模型加载与推理 API | Apache-2.0 |
| [Volcano](https://github.com/volcano-sh/volcano) | Volcano Job CRD 与 gang 调度 | Apache-2.0 |

基础镜像为 PyTorch 官方镜像，ParallelFormers 由官方 PyPI 包安装。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`。
- 单一 `worker` Task，副本数 = `--num_worker`（ParallelFormers 的模型切分发生在单节点内，
  多副本用于按 `VC_TASK_INDEX` 分片推理/多模型副本）。
- 作业名形如 `parallelformers-<pipeline-name>-<4hex>`；状态 `Completed` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/parallel-formers:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 inference.py` | 是 | 启动命令（脚本内调用 `parallelformers.wrap(model)`） |
| `--num_worker` | int | `2` | 否 | Worker 副本数（可按 `VC_TASK_INDEX` 分片） |

## 使用注意

- ParallelFormers 官方用法为进程内 API：`from parallelformers import parallel; parallel(model, ...)`
  （或旧版 `parallelformers.wrap`），单进程即可占用本节点全部 GPU；无需自研通信代码。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
