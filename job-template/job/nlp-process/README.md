# nlp-process

NLP 文本处理算子集合：单镜像 + 多运行文件，每个运行文件对应一个平台任务模板。
参数契约对齐官方 `05-任务模板/02-数据处理.md` nlp-process 节。

## 子模板与运行文件

| 平台任务模板 | 运行文件 | 用途 |
| --- | --- | --- |
| `nlp-clean-data` | `clean-data.py` | 文本清洗：无意义符号、格式规范、去重、异常规则、数值噪声、缺失值 |
| `nlp-replace-private-data` | `replace-data.py` | 隐私替换：email/IP/数字串 → PI:EMAIL / PI:IP / PI:NUMBER + 自定义词 |
| `nlp-filter-data` | `filter-data.py` | 文档质量过滤：长度/重复率/特殊字符率/敏感词率/中文占比 |
| `nlp-analyze-data` | `analyze-data.py` | 大模型自动分类（领域/任务/语言）+ 质量指标 |
| `markdown-to-qa` | `markdown-to-data.py` | Markdown/TXT → Alpaca/ShareGPT QA 数据集 |
| `expand-qa` | `expand-dataset.py` | QA 举一反三（llm/rule/both）+ 规则增强 |
| `question-generation` | `question-generation.py` | 文本 → 问题列表（LLM） |
| `question-answer-generation` | `question-answer-generation.py` | 文本 → 问答对数据集（LLM） |
| `question-answer-extension` | `question-answer-extension.py` | 问答对举一反三扩展（LLM） |

## 推荐链路

`replace-data.py`(可选脱敏) → `clean-data.py`(清洗) → `filter-data.py`(过滤) →
`analyze-data.py`(可选分析) → `markdown-to-data.py`(生成 QA) → `expand-dataset.py`(可选扩展)

## 大模型依赖约定

analyze-data / markdown-to-qa / expand-qa / question-* 走 OpenAI 兼容接口：
`--api-url/--api-key/--model` 优先，未传回落环境变量 `API_URL/API_KEY/MODEL`；
缺 API 地址显式报错非零退出。HTTP 实现用 requests 直连 `/chat/completions`
（openai 1.34 客户端与 httpx 0.29 不兼容，见仓库 MEMORY）。

## 与官方实现的差异（裁决在案）

- `filter-data.py` 剔除官方死参 `--perplexity`（官方注记其不参与过滤）；
- 重复率按 n-gram 重复实例占比度量（字 5-gram / 词 2-gram）——自然文本远低于官方默认阈值，
  逐字 unique 占比口径会把正常中文全部误杀；
- 规则增强的同义/近音替换在原文层级按词典键短语匹配（jieba 会把「机器学习」拆成两个 token，
  token 级匹配使词典失效）；
- `expand-qa` 增加 `--api-url/--api-key/--model`（官方表仅列 `--llm-params`，与其它 LLM 算子对齐）。

## 测试

```bash
cd job-template && PYTHONPATH=job/nlp-process ../.venv/bin/python -m unittest discover -s job/nlp-process/tests
```
