# deep-learning-framework（mindformers 子框架）

镜像：`ccr.ccs.tencentyun.com/cube-studio/deep-learning-framework:20270101`（**镜像需先执行 build.sh 构建推仓**）

模板 `mindformers` 的入口脚本为 `launcher-mindformers.py`，与同一镜像内的其他子框架
launcher 共用镜像但各自以任务模板「启动命令」指定入口。

## 上游项目与许可证

| 组件 | 用途 | 许可证 |
|------|------|--------|
| [MindSpore](https://github.com/mindspore-ai/mindspore) | MindFormers 运行时 | Apache-2.0 |
| [MindFormers](https://github.com/mindspore-ai/mindformers) | 大模型预训练/微调套件 | Apache-2.0 |
| [Kubeflow training-operator](https://github.com/kubeflow/training-operator) | PyTorchJob CRD（Master/Worker 调度载体） | Apache-2.0 |

## 调度形态

- 提交 Kubeflow `PyTorchJob`（`kubeflow.org/v1`，`plural: pytorchjobs`），作业名前缀 `mindjob-`。
- Master 1 个 + Worker `num_worker - 1` 个（Master 计入一个 worker）。
- Worker 命令末尾由 launcher 追加 MindFormers 组网所需的 5 个位置参数：
  `<WORKER_NUM> <LOCAL_WORKER> $MASTER_ADDR $MASTER_PORT $RANK`
  （`LOCAL_WORKER` 取 Pod 名最后一段序号，`MASTER_PORT` 缺省 23456）。
- 状态 `Succeeded` 退出码 0，否则 1。

## 启动参数

| 参数 | 类型 | 默认值 | 必填 | 说明 |
|------|------|--------|------|------|
| `--image` | str | `ccr.ccs.tencentyun.com/cube-studio/deep-learning-framework:20270101` | 否 | Worker 运行镜像 |
| `--working_dir` | str | `/mnt/` | 是 | 启动目录 |
| `--command` | str | `python3 mnist.py` | 是 | 训练启动命令，末尾会追加 worker 数/本机序号/master 地址端口/rank |
| `--num_worker` | int | `3` | 否 | Worker 总数，需与 MindFormers `device_num`/`rank_size` 一致 |

## 使用注意

- 本镜像内安装的是 PyPI 版 MindSpore/MindFormers；GPU/Ascend 训练可把 `--image`
  替换为对应官方镜像。
- 命令中不要写死 Pod IP，节点发现使用 Kubeflow 注入的 `MASTER_ADDR`/`MASTER_PORT`/`RANK`
  以及追加的 5 个位置参数。
