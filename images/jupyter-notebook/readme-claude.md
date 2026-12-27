# Claude Code 对接 notebook（G4-6）

`notebook:jupyter-conda-claude` 镜像档在 jupyter conda 镜像之上安装 claude-code CLI。
Claude Code 官方支持经 `ANTHROPIC_BASE_URL` 指向任意 OpenAI-Anthropic 兼容网关，
平台内使用有两条路径：

## 接入平台 vllm 推理服务（内网闭环）

模型域 M4-M6 落地后，平台自身即可提供 OpenAI 兼容端点（vllm serve）。notebook 创建时在
「环境变量」高级选项透传（或直接写入镜像 ENV）：

```bash
# notebook 高级环境变量示例（指向示例流水线部署的 qwen2 服务）
ANTHROPIC_BASE_URL=http://qwen2-example.service:8000/v1/
ANTHROPIC_AUTH_TOKEN=<平台推理服务的鉴权 token，未开启鉴权可留空>
```

随后在 notebook 终端即可：

```bash
claude --version          # 确认 CLI 可执行
claude                    # 交互模式，模型请求发往 ANTHROPIC_BASE_URL
```

> 说明：vllm 原生为 OpenAI 协议端点；如需严格 Anthropic Messages 协议，在 vllm 侧加
> 兼容网关（如 litellm `--config` 的 anthropic passthrough）后再指向它。env 透传机制为
> notebook 既有能力，无需平台侧改动。

## 接入国内模型代理

国内网关（如第三方 Anthropic 兼容代理）同理，替换 base url 与 token 即可：

```bash
ANTHROPIC_BASE_URL=https://<国内网关域名>/
ANTHROPIC_AUTH_TOKEN=<网关 api key>
```

## 验收口径

- 镜像档容器内 `claude --version` 可执行（构建后验证）；
- env 透传 `ANTHROPIC_BASE_URL` 指向平台 vllm 服务后完成一次调用（依赖 M4 模型部署）。