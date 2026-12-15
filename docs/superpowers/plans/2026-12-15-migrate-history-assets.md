# cube-studio 历史资产迁移 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `cube-studio-history`（v2025.07.01 基座 + 回植资产）中的 job 模板、service 模板、init 种子条目、aihub 应用集、国产卡示例、k8s charts、对话前端静态资产迁入 `cube-studio`，增强当前版本能力。

**Architecture:** 纯文件级搬迁（cp + diff -r 验证），唯一修改现有文件的环节是三个 init JSON 的条目合并（用带测试的脚本执行，current 条目零改动）。不运行、不部署。

**Tech Stack:** bash（cp/diff）、Python 3 stdlib（合并脚本，`python3 -I`）、git。

**Spec:** `docs/功能核查/08-历史仓库迁移可行性分析.md`（含接线点事实与验收清单 §7；执行者两份都读）

**源仓库（下称 `$H`）**：`/home/humphery/workspace/humphery755-dev/cube-studio-history`（分支 dev，HEAD f67adb1）
**目标仓库（下称 `$C`）**：`/home/humphery/workspace/humphery755-dev/cube-studio`（当前在 main，含未提交的 docs/功能核查/05–08 与本计划）

## Global Constraints

- 不修改 `$C` 任何现有文件的内容；唯一例外是 `myapp/init/{init-job-template,init-aihub,init-service}.json` 的**新增条目合并**，且 current 原有条目逐条零改动（程序校验）
- 所有迁移用 `cp -a`（保留属性），验收用 `diff -r` 全量一致性（08 §7）
- 纯静态验证：不 docker build、不运行平台
- 不引入 kube-batch（history 已在恢复工程中排除，保持）
- 合并计数以 **uuid** 为 init-aihub 条目身份（history 523 全唯一）：+21 条（08 文档 §3 的"+19"为 name 口径，以 uuid 为准，属 Ruling 记入 09）
- 所有 commit 尾部附 `Co-Authored-By: Claude Code <noreply@anthropic.com>`

## Review Focus

1. **init 合并破坏 current 条目** — Task 2 测试钉死：合并前后 current 原有条目逐 key `json.dumps` 等价、数量不变。
2. **aihub 目录缺失导致 `install/docker/Dockerfile:9 COPY aihub` 构建失败** — Task 3 验收钉死：`aihub/` 在构建上下文（仓库根）就位且 79 文件 diff 一致。
3. **distChat 放错位置导致 `/frontend/distChat/` 404** — Task 4 前置钉死：nginx `location /frontend/` root=/data/web + Dockerfile `COPY ./myapp/static/appbuilder/frontend ./frontend` ⇒ 目标必须是 `myapp/static/appbuilder/frontend/distChat/`。
4. **init-aihub 条目缺 uuid 字段时静默丢条目** — Task 2 测试钉死：无 uuid 条目抛异常（禁止静默降级）。
5. **模板目录部分复制（文件数漂移）** — Task 1/3 验收钉死：`diff -r` 退出码 0（逐文件一致）。

---

### Task 1: 建分支、文档入库、迁移 job-template 资产

**Files:**
- Create: `$C/job-template/job/{hadoop,horovod,kaldi_distributed_on_volcanojob,model_template,mxnet,ner,object_detection_on_darknet,paddle,pytorch_distributed_train_k8s,spark,tf_distributed_evaluation,tf_distributed_train,tf_distributed_train_k8s,tf_keras_train,tf_model_evaluation,tf_model_offline_predict,tf_plain_train,xgb_train_and_predict,yolov7}`（19 目录 162 文件）
- Create: `$C/job-template/service/{faceai,ner,target-detection,wenet}`（4 目录 32 文件）

**Interfaces:**
- Produces: 后续任务的分支 `feat/migrate-history-assets` 与已入库的设计文档（05–08+本计划）；模板目录供 Task 2 的 init 条目合并提供 UI 可见性

- [ ] **Step 1: 建分支并提交既有分析文档**

```bash
cd /home/humphery/workspace/humphery755-dev/cube-studio
git checkout -b feat/migrate-history-assets
git add docs/功能核查/05-样例与基础数据初始化分析.md docs/功能核查/06-技术栈合理性与开源版裁剪分析.md docs/功能核查/07-功能全集重组清单.md docs/功能核查/08-历史仓库迁移可行性分析.md docs/superpowers/plans/2026-12-15-migrate-history-assets.md
git commit -m "docs: 功能核查 05-08 与历史资产迁移计划"
```

- [ ] **Step 2: 复制 19 个 job 模板目录与 4 个 service 模板目录**

用循环 `cp -a $H/job-template/job/<dir> $C/job-template/job/`（目录清单见 Files），service 同理（`$C/job-template/service/` 目录不存在，需先创建）。

- [ ] **Step 3: 验证逐文件一致**

Run: `for d in <19 目录>; do diff -r $H/job-template/job/$d $C/job-template/job/$d || echo "MISMATCH $d"; done; diff -r $H/job-template/service $C/job-template/service; echo done`
Expected: 无 MISMATCH、`diff -r` 静默、输出 done。

- [ ] **Step 4: Commit**

```bash
git add job-template/
git commit -m "feat: 迁移历史仓库 job/service 模板（19+4 目录）"
```

### Task 2: init 种子条目合并（脚本 + TDD）

**Files:**
- Create: `docs/功能核查/scripts/merge_init_seeds.py`
- Test: `docs/功能核查/scripts/test_merge_init_seeds.py`
- Modify: `myapp/init/init-job-template.json`（112→163 key）、`myapp/init/init-aihub.json`（502→523 条）、`myapp/init/init-service.json`（5→13 key）

**Interfaces:**
- Consumes: Task 1 的模板目录（合并后条目在 UI 可见）
- Produces: `merge_dict(current: dict, history: dict) -> dict`（current 条目优先，新增 history 独有 key）；`merge_list_by_uuid(current: list, history: list) -> list`（current 顺序保持，history 独有 uuid 追加；条目缺 uuid 抛 `ValueError`）；CLI `merge_init_seeds.py --src <history init dir> --dst <current init dir>` 原地写回三个 json（UTF-8、ensure_ascii=False、indent=2）

- [ ] **Step 1: 写失败测试**（`test_merge_init_seeds.py`：dict 合并零改动+计数；list 按 uuid 合并、顺序保持、缺 uuid 抛 ValueError；含 subprocess CLI 冒烟——用临时目录合成 init 目录跑 `--src/--dst`）

- [ ] **Step 2: 运行确认 RED**

Run: `python3 -I docs/功能核查/scripts/test_merge_init_seeds.py -v`
Expected: FAIL（merge_init_seeds 模块不存在）

- [ ] **Step 3: 实现 `merge_init_seeds.py`**

按 Interfaces 的函数签名实现；CLI 依次合并三个文件名固定的 json。

- [ ] **Step 4: 运行确认 GREEN**

Run: `python3 -I docs/功能核查/scripts/test_merge_init_seeds.py -v`
Expected: PASS 全绿

- [ ] **Step 5: 应用合并**

Run: `python3 -I docs/功能核查/scripts/merge_init_seeds.py --src $H/myapp/init --dst myapp/init`
Expected: 输出三个文件的合并计数：job +51、aihub +21、service +8。

- [ ] **Step 6: 验收**

Run: `python3 -m json.tool myapp/init/init-job-template.json > /dev/null && python3 -m json.tool myapp/init/init-aihub.json > /dev/null && python3 -m json.tool myapp/init/init-service.json > /dev/null`，再跑内联 python 校验：合并后文件中 current 原有条目与 `git show HEAD:myapp/init/<file>` 版本逐条 `json.dumps(sort_keys=True)` 等价、数量不变、总数 163/523/13。
Expected: 三项 json 合法 + 零改动校验通过。

- [ ] **Step 7: Commit**

```bash
git add docs/功能核查/scripts/merge_init_seeds.py docs/功能核查/scripts/test_merge_init_seeds.py myapp/init/
git commit -m "feat: 合并历史仓库 init 种子条目（job+51/aihub+21/service+8）"
```

### Task 3: 迁移 aihub 应用集、国产卡示例、k8s charts

**Files:**
- Create: `aihub/`（79 文件，仓库根，与 myapp 平级）
- Create: `myapp/example/pipeline/{ascend,mindie,npu}/` 与 `myapp/example/pipeline/__init__.py`
- Create: `install/kubernetes/{alluxio,ceph,efk,frameworkcontroller,helm-install,ilogtail,juicefs,kafka,mindspore,paddle,spark,tmeps}/` + `{ns.yaml,pull_image_kubeflow.sh,pull_images.sh,readme.md,start-mini.sh}`（17 项）

**Interfaces:**
- Produces: `aihub/` 使 `install/docker/Dockerfile:9`（`COPY aihub /cube-studio/aihub`）构建上下文就位，与既有 `docker-compose.yml:63` 挂载、`entrypoint.sh:13-14` 符号链接（`static/aihub`，现存符号链接指向 `/cube-studio/aihub`）构成完整运行时链

- [ ] **Step 1: 复制三类资产**（`cp -a $H/aihub $C/`；`cp -a` example 3 目录与 `__init__.py`；`cp -a` charts 17 项）

- [ ] **Step 2: 验证逐文件一致与接线**

Run: `diff -r $H/aihub $C/aihub && diff -r $H/myapp/example/pipeline/ascend $C/myapp/example/pipeline/ascend && diff -r $H/myapp/example/pipeline/mindie $C/myapp/example/pipeline/mindie && diff -r $H/myapp/example/pipeline/npu $C/myapp/example/pipeline/npu && for d in alluxio ceph efk frameworkcontroller helm-install ilogtail juicefs kafka mindspore paddle spark tmeps; do diff -r $H/install/kubernetes/$d $C/install/kubernetes/$d || echo "MISMATCH $d"; done; test -d $C/aihub/deep-learning && echo wired`
Expected: 静默 + wired。

- [ ] **Step 3: Commit**

```bash
git add aihub/ myapp/example/pipeline/ install/kubernetes/
git commit -m "feat: 迁移 aihub 应用集、昇腾/MindIE 示例与 k8s charts"
```

### Task 4: 迁移对话前端 distChat

**Files:**
- Create: `myapp/static/appbuilder/frontend/distChat/`（76 文件，5.2MB 静态构建）

**Interfaces:**
- Consumes: 既有接线——`myapp/views/home.py:652` 引用 `/frontend/distChat/`；`install/docker/dockerFrontend/Dockerfile` `COPY ./myapp/static/appbuilder/frontend ./frontend`；`nginx.80.conf:12-16` `location /frontend/`（root /data/web）

- [ ] **Step 1: 前置验证挂载链**

Run: `test -f myapp/static/appbuilder/frontend/index.html && grep -n 'frontend/distChat' myapp/views/home.py && grep -n 'COPY ./myapp/static/appbuilder/frontend ./frontend' install/docker/dockerFrontend/Dockerfile`
Expected: 三项均命中（挂载链成立，目标路径确定为 `myapp/static/appbuilder/frontend/distChat/`）。

- [ ] **Step 2: 复制并验证**

Run: `cp -a $H/myapp/chatgpt-web/distChat myapp/static/appbuilder/frontend/ && diff -r $H/myapp/chatgpt-web/distChat myapp/static/appbuilder/frontend/distChat && test -f myapp/static/appbuilder/frontend/distChat/index.html && echo ok`
Expected: 静默 + ok。

- [ ] **Step 3: Commit**

```bash
git add myapp/static/appbuilder/frontend/distChat/
git commit -m "feat: 迁移 chatgpt-web 对话前端静态资产（/frontend/distChat/）"
```

### Task 5: 终验与迁移实施记录

**Files:**
- Create: `docs/功能核查/09-迁移实施记录.md`

**Interfaces:**
- Consumes: Task 1–4 全部产出与 08 §7 验收清单

- [ ] **Step 1: 执行 08 §7 全项验收**（diff -r 三组资产、init 计数 163/523/13、`aihub/` 存在、example 3 目录、charts 17 项、distChat 就位；逐项记录结果）

- [ ] **Step 2: 写 `09-迁移实施记录.md`**：迁移清单（文件数/commit）、Ruling（init-aihub 按 uuid 合并 +21，与 08 的 name 口径 19 的差异）、增益映射（L52-1/L53-1/L53-2/L76-1 补模板、L61-1 增 ollama/sd-webui 等 8 服务条目、L69-1 免费应用 28→49、L78-5/6/7 昇腾 MindIE 示例、L78-4/L81-1 对话前端就位——**注记 01–04 基于 a00ac22 基线不回改，增益以 09 为准**）、老镜像 tag 风险注记

- [ ] **Step 3: Commit**

```bash
git add docs/功能核查/09-迁移实施记录.md
git commit -m "docs: 历史资产迁移实施记录与增益映射"
```
