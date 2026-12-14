# cube-studio 功能清单核查 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 对照 README「功能清单」173 个条目逐条给出静态核查结论与 `路径:行号` 证据，产出四份文档：核对总表、逆向需求文档、缺口清单、README 属实性报告。

**Architecture:** 解析 README 25–83 行功能表为结构化条目清单（唯一事实源）→ 六个分组任务并行派核查子代理产出 JSON 证据片段（只写入仓库外 staging）→ 每组经独立验证子代理反向复核（🔴 100% 换关键词复搜、✅ 抽 ≥20% 行号核验）→ 生成脚本组装四份文档入库。

**Tech Stack:** Python 3 stdlib（解析/生成脚本，`python3 -I` 运行）、bash/sed/grep（行号抽查）、子代理（分组核查 + 独立验证）、Markdown 产出。

**Spec:** `docs/superpowers/specs/2026-12-14-cubestudio-feature-audit-design.md`（本计划从其论证，执行者两份都读）

## Global Constraints

- 纯静态核查：不运行平台、不访问数据库、不修改仓库任何现有文件（仅新增 `docs/功能核查/` 与 `docs/superpowers/`）
- 实现 = 本仓库内可运行/可消费的代码与配置；种子注册（init json）、`disable: True` 菜单、`price` 占位卡片、悬空 `gitpath` 不计实现
- vendored 第三方基础设施（install/ 下 argo/volcano/istio/prometheus/harbor manifests）：平台代码消费之 → 对接点证据；否则 🔗
- 结论合并：已实现 > 部分实现 > 仓库外对接 > 未实现，取最差；无法静态核实为独立维度
- 下划线：主变量 = `li` 内任意含 `<u>`；辅变量 = `li` 以 `<u>` 开头；部分下划线单列；一切计数以解析脚本输出为准
- 证据要求：✅/🟡 每条证据 `路径:行号` 必须真实且内容相关；🔴 需 ≥3 组检索关键词的检索记录；"商业版"/`price`/`enterprise` 记为 markers 元数据，不改变结论
- 中文输出，技术标识（模块名、文件名、函数名）保留原文
- 单文件 ≤1000 行
- 子代理产出隔离：核查/验证子代理只写 staging 目录 `~/.claude/skills/cubestudio-audit-workspace/`，严禁写仓库；最终 `docs/功能核查/` 由主代理写
- 所有 commit 尾部附 `Co-Authored-By: Claude Code <noreply@anthropic.com>`
- 证据区最低覆盖清单：`myapp/views|models|init|tasks|utils|tools|migrations|security.py|config.py|__init__.py|cli.py`、`myapp/frontend/src`、`myapp/vision`、`myapp/visionPlus`、`myapp/example/pipeline`、`job-template/job`、`images`、`install/`——外加全仓库检索兜底

## Review Focus

1. **商业版种子注册被误判为已实现**——`init-job-template.json` 96 处"商业版"、28 处 enterprise、多个 gitpath 悬空。定在 Task 5：feature-process 相关条目必须断言 gitpath 目标目录在仓库不存在时结论为 🔴 且 markers 记"商业版种子注册"。
2. **证据区清单外实现被漏判为未实现**——`myapp/vision`/`visionPlus`（拖拽编辑器）、`myapp/example/pipeline`（49 示例链路）、`images/`（镜像配方）、`security.py`/`config.py`（认证）。定在每个核查任务的附录 A 提示词（全证据区清单 + 全仓库 grep 兜底）与验证代理复搜。
3. **引用行号不存在或不相关**——定在每个分组任务的验证步骤：✅/🟡 抽 ≥20% 用 `sed -n '<line>p' <file>` 核验行号真实且内容与条目相关，不实即打回修正。
4. **下划线计数口径漂移**——定在 Task 1 断言：脚本输出 li 总数 173、主变量/辅变量/部分下划线计数，此后一切产出只用解析产物；Task 9 报告数字必须由片段重算一致。
5. **条目中文多义导致口径不一致**——定在附录 A：每条目 understanding 字段必填"按什么口径理解该条目"；验证代理拒绝空/含糊的 understanding。

---

### Task 1: 初始化——条目解析与核查基线

**Files:**
- Create: `docs/功能核查/scripts/parse_feature_list.py`
- Create: `docs/功能核查/00-条目清单.md`
- Create（仓库外）: `~/.claude/skills/cubestudio-audit-workspace/{fragments,verify,items.json}`

**Interfaces:**
- Produces: `items.json` —— 数组，元素字段 `{id, group, row, li_text, underline}`；`id` 形如 `L27-1`（README 行号-行内序号）；`group` 为模块分组列原文；`row` 为功能列原文；`li_text` 为去除 HTML 标签后的条目文本；`underline ∈ {full, partial, none}`（full = li 以 `<u>` 开头；partial = 含 `<u>` 但非开头；none = 无 `<u>`）。

- [ ] **Step 1: 建分支与 staging 目录**

```bash
cd /home/humphery/workspace/humphery755-dev/cube-studio
git checkout -b docs/feature-audit
mkdir -p docs/功能核查/scripts ~/.claude/skills/cubestudio-audit-workspace/fragments ~/.claude/skills/cubestudio-audit-workspace/verify
```

- [ ] **Step 2: 实现 `parse_feature_list.py`**

读 `README.md` 第 25–83 行功能表，逐行按列拆出 `group`/`row`/描述单元格，用正则 `<li>(.*?)</li>`（DOTALL）拆出全部条目，剥离标签得 `li_text`，按 Global Constraints 的下划线规则赋 `underline`，输出 `items.json`（`--out` 参数）。同时统计：数据行数、li 总数、主变量数（full+partial）、辅变量数（full）、partial 数、每 group 条目数。

- [ ] **Step 3: 运行并断言计数**

Run: `python3 -I docs/功能核查/scripts/parse_feature_list.py README.md --out ~/.claude/skills/cubestudio-audit-workspace/items.json`
Expected: li 总数 **173**；数据行 **57**；主变量/辅变量/partial 计数打印（记入 `00-条目清单.md` 头部）。若 li 总数 ≠173，停——检查解析（不动 README）。

- [ ] **Step 4: 生成 `00-条目清单.md`**

由脚本或手工从 `items.json` 生成：头部记四组计数；正文按 group 分组列表（id | li_text | underline 三态），每 li 一行。确认行数 ≤1000。

- [ ] **Step 5: Commit**

```bash
git add docs/功能核查/scripts/parse_feature_list.py docs/功能核查/00-条目清单.md
git commit -m "docs: 功能核查初始化——条目解析脚本与清单"
```

---

### Task 2: 分组核查 A——用户权限、基础能力、算力调度

**Files:**
- Create（staging）: `fragments/用户权限.json`、`fragments/基础能力.json`、`fragments/算力调度.json` → 冻结为 `.frozen.json`
- Create（staging）: `verify/T2-报告.md`

**Interfaces:**
- Consumes: `items.json`（Task 1）；本任务覆盖 group ∈ {用户权限, 基础能力, 算力调度} 的全部条目
- Produces: 附录 A 片段 schema（字段 `{id, group, row, li_text, underline, understanding, verdict, evidence, missing, search_log, markers, notes}`；`verdict ∈ {implemented, partial, missing, external, unverifiable}`；`evidence` 元素 `{file, line, quote}`）

**已知线索**：`myapp/views/home.py:508-536` 算力市场/存储资源/实例管理菜单 `disable: True`；认证在 `myapp/security.py`（MyappSecurityManager、RemoteUser）与 `myapp/config.py:81,560`（AUTH_TYPE/AUTH_HEADER_NAME）；views 无 vgpu 专项模块（但 `install/kubernetes/gpu/` 有 manifests——判对接点而非实现）；`install/kubernetes/scheduler-policy-config.json` 是调度策略线索。

- [ ] **Step 1: 派 3 个核查子代理**（每组 1 个），提示词按附录 A 填 `{GROUP}` 与 `{ITEMS}`（从 items.json 取该组全部条目），产出 `fragments/<组名>.json`
- [ ] **Step 2: 完整性校验**：片段覆盖该组全部 id 且无重复；每条目字段齐全；`understanding` 非空；`missing` 类条目 `search_log` ≥3 组关键词且覆盖 ≥4 个证据区；markers 记录了种子/菜单标记
- [ ] **Step 3: 派 1 个验证子代理**按附录 B 复核本任务全部片段：🔴 条目 100% 换关键词复搜；✅/🟡 抽 ≥20% 用 `sed -n '<line>p' <file>` 核验行号与相关性；不实引用/误判条目打回并列出具体修正
- [ ] **Step 4: 修正片段并冻结**为 `<组名>.frozen.json`，验证结论记入 `verify/T2-报告.md`
- [ ] **Step 5: 在 staging `PROGRESS.md` 记录任务完成**（该组条目数、结论分布、验证打回数）

---

### Task 3: 分组核查 B——数据管理、数据标注

**Files:** 同 Task 2 模式：`fragments/{数据管理,数据标注}.json` → `.frozen.json`；`verify/T3-报告.md`

**Interfaces:** Consumes `items.json`（group ∈ {数据管理, 数据标注}）；Produces 附录 A 片段（同 Task 2）

**已知线索**：数据标注（图/文/音/多模态）主体可能是外部项目（LabelStudio），需找本仓库对接点（如 labelstudio 相关配置/镜像引用/API）判 🔗 而非臆断；`myapp/views/view_dataset.py`、`view_sqllab.py`、`view_dimension.py`、`view_metadata.py` 是数据管理主证据；sqllab 引擎支持看 `myapp/utils/sqllab/`。

- [ ] **Step 1: 派 2 个核查子代理**（附录 A），产出 `fragments/<组名>.json`
- [ ] **Step 2: 完整性校验**（同 Task 2 Step 2）
- [ ] **Step 3: 派 1 个验证子代理**（附录 B），🔴 100% 复搜、✅/🟡 ≥20% 行号核验，输出打回清单
- [ ] **Step 4: 修正冻结** + `verify/T3-报告.md`
- [ ] **Step 5: 记录 `PROGRESS.md`**

---

### Task 4: 分组核查 C——在线开发

**Files:** `fragments/在线开发.json` → `.frozen.json`；`verify/T4-报告.md`

**Interfaces:** Consumes `items.json`（group = 在线开发，2 行约 32 条）；Produces 附录 A 片段

**已知线索**：notebook 行证据面广：`myapp/views/view_notebook.py`（896 行）、`images/jupyter-notebook/`、`images/theia/`；「在线 ide 支持 claude code 对接」查 `myapp/utils/` 与前端 `AiChatBot` 组件；「ssh jumpproxy」查 `myapp/utils/py/`；镜像构建在 `myapp/views/view_docker.py` 与 `install/docker/`。

- [ ] **Step 1: 派 1 个核查子代理**（附录 A），产出 `fragments/在线开发.json`
- [ ] **Step 2: 完整性校验**（同 Task 2 Step 2）
- [ ] **Step 3: 派 1 个验证子代理**（附录 B），输出打回清单
- [ ] **Step 4: 修正冻结** + `verify/T4-报告.md`
- [ ] **Step 5: 记录 `PROGRESS.md`**

---

### Task 5: 分组核查 D——模型训练

**Files:** `fragments/模型训练.json` → `.frozen.json`；`verify/T5-报告.md`

**Interfaces:** Consumes `items.json`（group = 模型训练，12 行约 73 条，本计划最大分组）；Produces 附录 A 片段

**已知线索**：特征处理 20+ 算子无实现目录（`job-template/job/pkgs/` 仅 11 文件），但 `myapp/init/init-job-template.json` 有 23 个相关注册、96 处"商业版"、28 处 enterprise、多个 gitpath 悬空——每个特征处理条目必须断言 gitpath 目标目录不存在（Review Focus 1）；`myapp/example/pipeline/` 49 个示例链路是算子能力的部分证据（判 🟡 的常见来源）；`job-template/job/{pytorch,tf,xgb,ray,volcano,deploy-service,model_register,datax,dataset}` 为已实现算子主证据；定时调度/补录/实例依赖看 `view_pipeline.py` 与 `myapp/tasks/schedules.py`。

- [ ] **Step 1: 派 1 个核查子代理**（附录 A，条目多可令其分批处理），产出 `fragments/模型训练.json`
- [ ] **Step 2: 完整性校验**（同 Task 2 Step 2；重点：feature-process 条目 markers 是否含"商业版种子注册"）
- [ ] **Step 3: 派 1 个验证子代理**（附录 B），输出打回清单
- [ ] **Step 4: 修正冻结** + `verify/T5-报告.md`
- [ ] **Step 5: 记录 `PROGRESS.md`**

---

### Task 6: 分组核查 E——模型管理/推理服务、监控

**Files:** `fragments/{模型管理-推理服务,监控}.json` → `.frozen.json`；`verify/T6-报告.md`

**Interfaces:** Consumes `items.json`（group ∈ {模型管理/推理服务, 监控}）；Produces 附录 A 片段

**已知线索**：推理服务主证据 `view_inferenceserving.py`（1357 行）、`view_serving.py`、`job-template/job/deploy-service/`；「大模型网关」线索在 `view_serving.py`/`view_inferenceserving.py` 的 gateway 字样——需细查是 ingress 网关还是 LLM 网关；监控看 `view_total_resource.py`、`install/kubernetes/prometheus/`、`install/kubernetes/istio/`；消息推送查 `myapp/utils/log.py` 或 `view_log.py` 与 wechat/dingtalk 字样；「vgpu 负载」等 vgpu 宣称预期 🔴（无专项代码），但 `install/kubernetes/gpu/` 有 manifests 需按约束判对接点。

- [ ] **Step 1: 派 2 个核查子代理**（附录 A），产出 `fragments/<组名>.json`
- [ ] **Step 2: 完整性校验**（同 Task 2 Step 2）
- [ ] **Step 3: 派 1 个验证子代理**（附录 B），输出打回清单
- [ ] **Step 4: 修正冻结** + `verify/T6-报告.md`
- [ ] **Step 5: 记录 `PROGRESS.md`**

---

### Task 7: 分组核查 F——AIHUB、大模型

**Files:** `fragments/{AIHUB,大模型}.json` → `.frozen.json`；`verify/T7-报告.md`

**Interfaces:** Consumes `items.json`（group ∈ {AIHUB, 大模型}）；Produces 附录 A 片段

**已知线索**：AIHUB 应用实体在外部应用仓库（`myapp/init/init-aihub.json` 502 处 price、`model_aihub.py:60-62` 对 price>0 渲染"商业版"、`myapp/static/aihub/` 目录不存在）——应用卡片的实现主体是仓库外，判 🔗 并指出对接点（init json + view_aihub.py）；「400+ 预训练模型」数量宣称 → ⚪；大模型训练/微调看 `job-template`（无 llama-factory 模板目录但 `example/pipeline/llamafactory/` 存在）与 init-job-template 中相关注册；智能对话主证据 `view_chat.py`（1535 行）、`init-chat.json`、`model_chat.py`；大模型网关/流式接口细查 `view_inferenceserving.py`。

- [ ] **Step 1: 派 2 个核查子代理**（附录 A），产出 `fragments/<组名>.json`
- [ ] **Step 2: 完整性校验**（同 Task 2 Step 2）
- [ ] **Step 3: 派 1 个验证子代理**（附录 B），输出打回清单
- [ ] **Step 4: 修正冻结** + `verify/T7-报告.md`
- [ ] **Step 5: 记录 `PROGRESS.md`**

---

### Task 8: 核对总表与逆向需求文档

**Files:**
- Create: `docs/功能核查/scripts/generate_docs.py`
- Create: `docs/功能核查/01-核对总表/00-索引.md` + 每模块分组一个 `<序号>-<组名>.md`（11 个）
- Create: `docs/功能核查/02-逆向需求文档/` 下按模块分组拆分（仅含 implemented/partial 条目；无 ✅/🟡 的分组不建文件，索引注明）

**Interfaces:**
- Consumes: 全部 `fragments/*.frozen.json`（verdict ∈ {implemented, partial, missing, external, unverifiable}；显示映射 ✅🟡🔴🔗⚪）
- Produces: 01 总表每行固定列：`id | 结论 | 理解口径 | 证据/检索记录 | markers`；02 每条目小节：实际行为、实现链路（视图→模型/菜单/模板）、证据引用

- [ ] **Step 1: 实现 `generate_docs.py`**：读全部 `.frozen.json`，生成 01（按组拆分 + 索引）与 02（仅 implemented/partial，按组拆分）
- [ ] **Step 2: 运行生成**

Run: `python3 -I docs/功能核查/scripts/generate_docs.py --fragments ~/.claude/skills/cubestudio-audit-workspace/fragments --out docs/功能核查`
Expected: 01 覆盖 173 个 id 恰好一次；每个文件行数 ≤1000；02 条数 = 全部片段中 implemented+partial 计数。

- [ ] **Step 3: 一致性抽查**：随机取 10 个条目，比对生成文档与 `.frozen.json` 对应字段完全一致
- [ ] **Step 4: 人工复核**：索引导航、组名排序、结论符号映射无误；总表头部注明"静态核查，基于 commit a00ac22"
- [ ] **Step 5: Commit**

```bash
git add docs/功能核查/scripts/generate_docs.py docs/功能核查/01-核对总表 docs/功能核查/02-逆向需求文档
git commit -m "docs: 功能核查——核对总表与逆向需求文档"
```

---

### Task 9: 缺口清单、属实性报告与终验

**Files:**
- Create: `docs/功能核查/03-缺口清单.md`
- Create: `docs/功能核查/04-README属实性报告.md`
- Modify: `docs/功能核查/scripts/generate_docs.py`（或新增 `generate_summary.py`）

**Interfaces:**
- Consumes: 全部 `.frozen.json`
- Produces: 03 分两栏——**A 开源版内缺口**（missing/partial 且 markers 无"商业版"/price/enterprise 标记）/ **B 商业版或仓库外功能**（带上述标记或 verdict=external，列明标记与外部主体）；04 交叉表（underline 三态 × verdict 五类）、双分母占比（可判定条目分母 + 全量 173 分母敏感性表）、下划线与商业版标记一致性对照、头条结论

- [ ] **Step 1: 扩展生成脚本**产出 03/04（数字全部由片段重算，不手抄）
- [ ] **Step 2: 运行并校验数字**：03 两栏条目数之和 = missing+partial 计数；04 交叉表合计 = 173；两处分母口径分别标注
- [ ] **Step 3: 撰写头条结论**：如实陈述下划线与未实现的相关性（用"相关/一致"，不用因果或独立性词汇）；标注"商业版"标记与下划线高度共线
- [ ] **Step 4: 终验（Review Focus 五条全量复检）**：① 悬空 gitpath 条目结论正确；② 抽查 3 个 🔴 的复搜记录仍在；③ 随机 10 处行号 `sed -n` 复核；④ 计数与 items.json 一致；⑤ understanding 无空
- [ ] **Step 5: Commit**

```bash
git add docs/功能核查/03-缺口清单.md docs/功能核查/04-README属实性报告.md
git commit -m "docs: 功能核查——缺口清单与属实性报告"
```

- [ ] **Step 6: 交付**：向用户汇报四份文档位置、结论分布、头条发现，并列出验证打回与修正记录

---

## 附录 A：核查子代理提示词模板

> 你是代码库审计员。任务：对 cube-studio 仓库（`/home/humphery/workspace/humphery755-dev/cube-studio`，纯静态核查，禁止运行/修改任何代码）中 README 功能清单的若干条目逐一给出核查结论。
>
> **输入**：`~/.claude/skills/cubestudio-audit-workspace/items.json` 中 group = {GROUP} 的条目。
>
> **判定语义**（严格遵守）：
> - implemented = 本仓库存在可运行的实现链路（视图端点+模型/菜单/模板等，证据 `路径:行号` + 引文）；
> - partial = 部分子能力实现，`missing` 列出缺失子能力；
> - missing = 全面检索无实现，`search_log` ≥3 组关键词、每组注明覆盖的证据区与零命中结论；
> - external = 实现主体在外部项目/镜像（LabelStudio、AIHub 应用集、商业版等），须给本仓库对接点行号；纯数量宣称、镜像内容、运行时行为 → unverifiable；
> - **种子注册（init json）、`disable: True` 菜单、`price` 占位卡片、悬空 `gitpath` 不算实现**；实现位于清单外路径也计入（全仓库 grep 兜底）；
> - "商业版"/`price`/`enterprise` 标记写入 `markers`，不改结论；vendored manifests（argo/volcano/istio/prometheus）被平台代码消费时作对接点证据。
>
> **证据区最低覆盖清单**：`myapp/views|models|init|tasks|utils|tools|migrations|security.py|config.py|__init__.py|cli.py`、`myapp/frontend/src`、`myapp/vision`、`myapp/visionPlus`、`myapp/example/pipeline`、`job-template/job`、`images`、`install/`，外加全仓库检索。
>
> **输出**：只写 JSON 到 `~/.claude/skills/cubestudio-audit-workspace/fragments/{GROUP}.json`，元素字段：`{id, group, row, li_text, underline, understanding, verdict, evidence: [{file, line, quote}], missing: [str], search_log: [str], markers: [str], notes: str}`。`understanding` 必填"按什么口径理解该条目"；每条 `evidence.line` 必须是真实存在的行号（先 Read 确认）。禁止写仓库目录。
>
> （环境：GateGuard 会拦截会话内第一条 Bash 命令与每个新路径的首次 Write——陈述事实后原样重试即可。）

## 附录 B：验证子代理提示词模板

> 你是审计复核员。对 `~/.claude/skills/cubestudio-audit-workspace/fragments/<任务对应片段>` 的核查结论做反向复核（纯静态，禁止修改任何文件）：
> 1. 全部 verdict=missing 条目：换一组不同关键词独立重搜（覆盖证据区清单），确认零命中；若搜到实现痕迹，给出证据并打回；
> 2. verdict ∈ {implemented, partial} 条目抽 ≥20%：对每条 evidence 用 `sed -n '<line>p' <file>` 核验行号真实、内容与条目相关，不实即打回；
> 3. 检查 markers 是否遗漏商业版/price/enterprise 标记（查 `myapp/init/*.json`）；
> 4. 检查 understanding 是否为空或含糊。
> 输出复核报告到 `~/.claude/skills/cubestudio-audit-workspace/verify/<T号>-报告.md`：每条打回记录（条目 id、问题、证据、建议结论）。禁止写仓库目录。
> （环境：GateGuard 会拦截会话内第一条 Bash 命令与每个新路径的首次 Write——陈述事实后原样重试即可。）
