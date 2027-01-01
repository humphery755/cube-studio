# chatgpt

OpenAI 兼容接口批量调用算子（入口 `start.py`，平台任务模板 `chatgpt`）。

## 上游开源项目

- [openai/openai-python](https://github.com/openai/openai-python)（MIT，OpenAI 兼容客户端 SDK）
- 调用 `client.chat.completions.create(...)`（可对接 OpenAI / vLLM / 任意 `/v1/chat/completions` 兼容服务）

## 镜像与构建

- 镜像：`$HUBHOST/chatgpt:20270101`
- 构建：`bash job/chatgpt/build.sh`
- 工作目录：`/app`，命令：`python start.py`

## 启动参数（argparse 全集）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--api_base` | str | `https://api.openai.com/v1` | OpenAI 兼容 API 地址 |
| `--api_key` | str | 空（回落 `OPENAI_API_KEY`） | API Key，缺失显式报错 |
| `--model` | str | `gpt-3.5-turbo` | 模型名 |
| `--input_file` | str | 空 | 输入文件：txt 按行 / jsonl（`input_field` 字段）/ json 数组 |
| `--input_field` | str | `prompt` | json/jsonl 中 prompt 字段名 |
| `--prompt` | str | 空 | 单条 prompt（未传 input_file 时使用） |
| `--output_file` | str | `chatgpt_output.jsonl` | 输出 jsonl 路径（按输入顺序） |
| `--system_prompt` | str | `You are a helpful assistant.` | system 消息 |
| `--temperature` | float | `0.7` | 采样温度 |
| `--top_p` | float | `0.95` | nucleus 采样 |
| `--max_tokens` | int | `1024` | 最大生成 token |
| `--n` | int | `1` | 每条输入生成回复数 |
| `--concurrency` | int | `4` | 并发请求数 |
| `--max_retries` | int | `3` | SDK 失败重试次数 |
| `--request_timeout` | float | `120.0` | 单请求超时（秒） |

## 输出

每条输入一行 JSON：`{"index", "prompt", "responses": [...], "model", "usage"}`，顺序与输入一致。

## 测试

```bash
cd job-template && PYTHONPATH=job/chatgpt ../.venv/bin/python -m unittest discover -s job/chatgpt/tests
```
