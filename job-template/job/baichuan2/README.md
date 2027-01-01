# baichuan2 微调算子

镜像：`ccr.ccs.tencentyun.com/cube-studio/baichuan2:20270101`（**镜像需先执行 build.sh 构建推仓**）

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [Baichuan2](https://github.com/baichuan-inc/Baichuan2) | Baichuan2-7B/13B 微调代码 | Apache-2.0（代码；模型权重另遵循 Baichuan 2 Model License） |
| [DeepSpeed](https://github.com/deepspeedai/DeepSpeed) | 微调分布式引擎（ZeRO） | Apache-2.0 |
| [transformers](https://github.com/huggingface/transformers) | 模型与 Trainer | Apache-2.0 |
| [Volcano](https://github.com/volcano-sh/volcano) | Volcano Job CRD 与 gang 调度 | Apache-2.0 |

基础镜像为 PyTorch 官方 devel 镜像，DeepSpeed/transformers 由官方 PyPI 包安装。
模板沿用旧种子语义：在 `/root/baichuan2/fine-tune/` 下用 DeepSpeed 执行 `fine-tune.py`。

## 调度形态

- 提交 `batch.volcano.sh/v1alpha1` 的 `Job`，`schedulerName: volcano`、`queue: default`。
- 单一 `worker` Task，副本数 = `--num_worker`，`minAvailable = num_worker`。
- Volcano 注入 `VC_WORKER_HOSTS`、`VC_WORKER_NUM`、`VC_TASK_INDEX`；
  多机微调在 `--command` 脚本中按 `VC_WORKER_HOSTS` 生成 deepspeed hostfile。
- 作业名形如 `baichuan2-<pipeline-name>-<4hex>`；状态 `Completed` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--work_images` | str | `ccr.ccs.tencentyun.com/cube-studio/baichuan2:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/root/baichuan2/fine-tune/` | 是 | 微调代码（`fine-tune.py`）所在目录 |
| `--command` | str | `deepspeed fine-tune.py --report_to none --save_strategy epoch --lr_scheduler_type constant` | 是 | 微调启动命令（可按需追加 `--model_name_or_path`/`--data_path` 等参数） |
| `--num_worker` | int | `2` | 否 | 分布式 Worker 数量（每节点一个 Worker） |

## 使用注意

- 模型权重与训练数据请通过平台挂载目录提供，命令里用 `--model_name_or_path` 指向挂载路径。
- 多机 DeepSpeed 需在命令内先拉起 sshd 并生成 hostfile（host 列表取自 `VC_WORKER_HOSTS`）。
- 平台注入 `NCCL_DEBUG=INFO`、`GPU_NUM`，并按配额声明 GPU/RDMA 资源。
