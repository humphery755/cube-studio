# aihub 任务模板

aihub 算子包含两个任务模板，共用镜像 `ccr.ccs.tencentyun.com/cube-studio/aihub:20270101`：

| 模板 | 入口 | 作用 |
| --- | --- | --- |
| `aihub-register` | `python3 launcher.py` | 把应用代码目录注册为 AIHub 应用（调平台接口写 aihub 表） |
| `aihub-inference` | `python3 client.py` | 批量调用已部署 AIHub 应用的同步推理接口，结果写回文件 |

## aihub-register

输入：应用代码目录 `--code_dir`（含 `app.py` 与 `python app.py info` 生成的 `info.json`；
目录名必须与 `Model.name` 一致，小写字母/数字/中划线）。

| 参数 | 说明 |
| --- | --- |
| `--code_dir` | 应用代码目录（必填） |
| `--name` `--version` `--label` `--describe` `--field` `--scenes` `--pic` `--images` `--doc` `--hot` `--price` `--source` | 覆盖 info.json 同名字段（可选） |
| `--category` | aihub 代码根下的分类目录（默认 `deep-learning`） |
| `--dest_dir` | aihub 代码根目录（默认环境变量 `AIHUB_CODE_DIR`；模板默认挂载 `/data/k8s/kubeflow/global/cube-studio/aihub`） |

流程：校验目录与 `app.py` → 读取 `info.json` → CLI 参数覆盖 → 复制代码到 `<dest_dir>/<category>/<name>`
→ `POST <HOST>/model_market/all/api/register`（`Authorization: SECRET`）写平台 aihub 表。

环境变量：`HOST`（平台地址，默认 `KFJ_MODEL_REPO_API_URL` 或 `http://kubeflow-dashboard.infra`）、
`SECRET`（用户 token，默认 `KFJ_CREATOR`）。

## aihub-inference

| 参数 | 说明 |
| --- | --- |
| `--input_file` | 输入数据（CSV 或 JSONL，必填） |
| `--save_file` | 输出文件（`.jsonl` 写 JSONL，其余写 CSV：原列 + `--output_column`，必填） |
| `--aihub_name` | 已部署的 AIHub 应用名（必填） |
| `--aihub_version` | 应用版本（默认 `latest`） |
| `--host` | 直接指定推理接口地址前缀（留空则用集群内地址 `http://<name>.aihub:80/...`） |
| `--input_column` | 输入列名：该列为 JSON 字符串作为推理入参；留空则整行作为入参 |
| `--output_column` | 结果列名（默认 `result`，值为推理 `result` 的 JSON） |

接口：`POST /aihub/<name>/api/model/<name>/version/<ver>/`（见 AIHub 模型市场文档 4.2.2）。
任一条记录推理失败立即抛错并以非 0 退出（不静默跳过）。

## 构建

```bash
cd job-template && bash job/aihub/build.sh   # 镜像 tag 与种子补丁保持一致：aihub:20270101
```

## 单测

```bash
cd job-template && PYTHONPATH=job/aihub ../.venv/bin/python -m unittest discover -s job/aihub/tests
```
