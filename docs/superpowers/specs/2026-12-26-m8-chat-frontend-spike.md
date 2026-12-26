# M8 chat 前端重建协议评估 spike（L82-1 残项）

> 执行：批次 B3 代理，2026-12-26。依 `docs/superpowers/plans/2026-12-26-gap-full-implementation.md` 批次 B3-M8 的
> 降级边界裁决：「若重建发现 chatgpt-web 与平台后端协议差异过大（如强依赖 OpenAI 透传），记档后降级为
> 『仅 truncate 后端 + 前端残项维持现状』再议」。

## 1. 现状

chat 前端 = chatgpt-web 预构建静态资产（已入库 `myapp/static/appbuilder/frontend/distChat/`，commit `1ee8f9c`，**无源码**）。
`myapp/static/appbuilder/frontend/distChat/` 下仅 `assets/*.js`（minified bundle）+ `index.html`/`sw.js` 等，无
`package.json`/`.ts`/`.vue`。git history 检索无任何 chatgpt-web 源码或构建脚本。

## 2. 平台后端契约（既有，Phase 1 已稳定）

`view_chat.py` 的 `chat()`（`route_base=/chat_modelview/api` 与 `Chat_View_Api` 的 `/aitalk_modelview/api`）：

- **场景制**：按场景 CRUD——前端经 `/aitalk_modelview/api/`（list/add/put/delete）管理多场景；对话 `POST /aitalk_modelview/api/chat/<sceneName>`，
  body `{search_text, session_id, request_id, search_audio, search_image, enable_tts, stream, ...}`；session_id 为组合键 `{user}_{scene}_{session}`。
- **SSE 包装**：流式响应以 `TQJXQKT0POF6P4D:{json}.{finish,status,result:[{text}]}` + `\n\n` 分块；已装入 distChat bundle（`index-f1bbf0b9.js` 含该标记）。
- **多模态/扩展**：语音 `search_audio`（asr）、图片 `search_image`（image_to_text）、`enable_tts`、Redis 会话历史 `chat_<session_id>`、
  知识召回、M9 安全/搜索开关。均非 OpenAI 直连。
- 会话历史在 Redis，`clear` 端点先例；M8 新增 `POST /chat_modelview/api/truncate/<session_id>`（body `{keep, sync_chatlog}`）。

## 3. 上游源码可达性

`https://codeload.github.com/Chanzhaoyu/chatgpt-web/tar.gz/refs/heads/main` 经本地代理可达（HTTP 200，tarball ~1.7MB）。
→ 源码**可得**（本轮 spike 已拉取验证）。

## 4. 上游协议差异（spike 结论核心）

解包 `chatgpt-web-main/service/src/chatgpt/index.ts`：

- 上游后端强依赖 **OpenAI 直连透传**：`import { ChatGPTAPI, ChatGPTUnofficialProxyAPI } from 'chatgpt'`；未配 `OPENAI_API_KEY` /
  `OPENAI_ACCESS_TOKEN` 即 `throw new Error`；错误码文案 `[OpenAI] ...`（401/403/502...）；请求 `POST /chat-messages`/`chat-process`
  透传 OpenAI，无场景概念、无 Redis 多会话、无多模态 asr/image、无知识召回、无 aitalk CRUD。
- 其 SSE 为 OpenAI chunk 直出或 `"text"` 块，**非**平台 `TQJXQKT0POF6P4D:` 包装。
- 平台后端种子的对话链路（`view_chat.py chat()`→`chatgpt()`→`llm_url` 服务）与上游 OpenAI 透传在
  会话/场景/多模态/SSE 编码四个维度全部不一致。

## 5. 裁决：降级（记档）

**重建上游 chatgpt-web 并接入平台后端 = 重做当前已入库 distChat bundle 里全部平台化改造**（aitalk 场景 CRUD、
`TQJXQKT0POF6P4D:` SSE 解析、组合 session_id、asr/image/tts 多模态字段、Redis 历史、knowledge/安全/搜索开关），
且改造源（被适配的 chatgpt-web 分支源码）不在本仓库、不可迭代。投入与风险不成比例，且与仓库「预构建加入库、无源码、
能力归属待模型域需求设计裁决」（`03-缺口清单.md L82-1`）现状一致。

**结论**：按计划降级分支执行——仅交付 `POST /chat_modelview/api/truncate/<session_id>` 后端（截断 Redis 会话历史，
可选 `sync_chatlog` 同步删 ChatLog；单测 17 例绿），作为「修改问题/答案重试」两场景共用的后端原语；前端残项
（多窗口、编辑重发入口、复制/导出）**维持现状**（distChat 不动），留待后续拿到可迭代前端源码再议。

**禁止**：不以半成品替换 `myapp/static/appbuilder/frontend/distChat/` 静态资产（铁律 10、计划 Global Constraint）。