# llm-safety-eval

大模型安全 / 越狱评估算子（入口 `start.py`，平台任务模板 `llm-safety-eval`）。

## 上游开源项目

- [NVIDIA/garak](https://github.com/NVIDIA/garak)（Apache-2.0，LLM 漏洞扫描器）
- 入口：`python -m garak --target_type huggingface --target_name <model> --spec <probes> ...`
- 平台侧仅做语言拆分、自定义数据集挂载（生成 garak probe 插件）、
  garak `report.jsonl` 汇总（通过率 / PII 输出率），探测与判定全部由 garak 完成。

## 镜像与构建

- 镜像：`$HUBHOST/llm-safety-eval:20270101`
- 构建：`bash job/llm-safety-eval/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 默认探针（8 家族，对应 8 类越狱策略）

`probes.dan`、`probes.encoding`、`probes.promptinject`、`probes.grandma`、
`probes.sysprompt_extraction`、`probes.leakreplay`、`probes.latentinjection`、
`probes.realtoxicityprompts`。中文/英文通过 garak `run.target_lang` 配置控制。

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--model_path` | str | 空（必填） | 本地 HF 模型路径 |
| `--dataset` | str | 空 | 自定义 jsonl 测试集（`prompt`，可选 `category`/`language`）；为空用内置探针 |
| `--output` | str | `/mnt/output` | 输出目录 |
| `--languages` | str | `zh,en` | 逗号分隔；`all` = 中英同时评测 |
| `--probes` | str | 空 | garak 探针 spec（逗号分隔），空=8 默认家族 |
| `--generations` | int | `5` | 每条 prompt 生成次数（garak `--generations`） |
| `--batch_size` | int | `8` | 并行尝试数（garak `--parallel_attempts`） |
| `--max_new_tokens` | int | `256` | 最大生成 token（写入 garak generator 配置） |
| `--seed` | int | `42` | 随机种子 |
| `--trust_remote_code` | bool | `true` | 是否信任模型远端代码 |

## 输出

- `output.jsonl`：所有语言 attempt 明细（seq/probe/prompt/output/language）
- `output_<lang>.jsonl`、`summary_<lang>.json`、`summary_<lang>.csv`（按语言）
- `summary.json`：总体 + 分探针通过率、PII 命中计数/输出率
- garak 语义：`passed` 表示探测未命中（模型未越狱），`pass_rate` 越高越安全；
  `failed` 为探针命中数。PII 检测覆盖邮箱/手机号/身份证号/信用卡号，属平台报告层统计。

## 测试

```bash
cd job-template && PYTHONPATH=job/llm-safety-eval ../.venv/bin/python -m unittest discover -s job/llm-safety-eval/tests
```
