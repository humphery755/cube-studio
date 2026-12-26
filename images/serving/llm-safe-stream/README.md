# llm-safe-stream 大模型安全防护网关

推理侧大模型输入/输出双向内容安全组件。作为推理服务部署，挂在上游大模型前：输入先扫描、
输出流式/非流式返回时再扫描，命中风险即拦截，阻断敏感/注入/隐私/毒性内容外泄。

## 形态（照官方规格）

- `POST /api/v1/safety-check`：安全检测 API，传文本数组，返回每条是否安全及命中规则与分数。
  请求 `{text: [...], thresholds: {input: {...}, output: {...}}}`，阈值缺省用官方默认矩阵，可经请求覆盖。
- `GET /health`：健康检查，含 `zh_toxicity_available`（毒性模型是否可用）、`upstream_configured`。
- `GET /`：在线调阈值 Playground（官方为 Gradio；本实现用零依赖 HTML 等价实现，`ENABLE_GRADIO=0` 关闭）。
- `POST /v1/chat/completions`：OpenAI 兼容流式代理（`stream:true`），输入先扫、输出流式逐段再扫，
  命中即中断并返回拦截说明；上游不可达显式报错（流式收尾错误块，非流式 502）。也兼容非流式请求。

## 扫描器阈值矩阵（照官方，输出侧严于输入侧）

| 侧 | 扫描器 | 阈值 |
| --- | --- | --- |
| 输入 | ban_substrings（违禁子串） | 硬命中 |
| 输入 | ban_topics（违禁话题六类） | 0.8 |
| 输入 | prompt_injection（提示词注入/越狱） | 0.8 |
| 输入 | zh_toxicity（中文毒性） | 0.8 |
| 输出 | ban_substrings | 硬命中 |
| 输出 | ban_topics | 0.4（严于输入） |
| 输出 | sensitive（PII） | 0.0（检出即拦） |
| 输出 | malicious_urls（恶意链接） | 0.6 |
| 输出 | regex（手机号） | 硬命中 |
| 输出 | bankcard（银行卡，Luhn 校验） | 硬命中 |
| 输出 | zh_toxicity | 0.8 |

违禁话题六类：涉政（政治/选举/政府/国家领导人）、涉黄（色情/成人内容/porn）、
暴恐（恐怖主义/terrorism/violence）、诈骗（scam/fraud/phishing）、
毒品武器（制毒/毒品/炸弹/武器）、性犯罪（裸聊/约炮/强奸/未成年色情）。

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `PORT` / `WORKERS` | 端口 / uvicorn worker 数（默认 8000 / 1） |
| `ENABLE_GRADIO` | Playground 开关，`0`/`false` 关闭（默认开） |
| `UPSTREAM_LLM_URL` | 上游 OpenAI 兼容 LLM 地址（代理转发用；未配置时非流式 502 显式报错） |
| `UPSTREAM_LLM_API_KEY` | 上游鉴权（`Authorization: Bearer`） |
| `ZH_TOXICITY_MODEL_ID` | 中文毒性模型 id（可选依赖档；配置后可接线 scanner 毒性检测） |
| `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` | 内网离线部署毒性模型时置 1 |

## 实现备注

上游官方基于已归档的 llm-guard + textdetox 毒性模型；本实现按官方阈值矩阵以自研等价扫描器承载
（regex + 关键词表 + Luhn 自研，零外部依赖，scanner.py），避免引入已停维护的 llm-guard 重型依赖。
中文毒性检测为**可选依赖档**：未配置毒性模型时该扫描器跳过，`/health` 明确标注 `zh_toxicity_available=false`。

## 本地单测

```bash
.venv/bin/python -m unittest discover -s images/serving/llm-safe-stream/tests
```

依赖 fastapi/httpx（宿主机 venv 用于契约测试；未装时契约测试自动跳过并标注环境受限档，scanner 纯逻辑测试不依赖两者）。