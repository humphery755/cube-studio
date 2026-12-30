# Label Studio 集成 + Authentik 统一认证 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 平台切 Authentik OIDC 统一登录（API 兼容保留）+ 项目组→Authentik 组同步器 + LS 纳管部署清单与 IdP bootstrap——代码先行（配置面+mock 单测），真实 Authentik/LS 联调留待环境就绪。

**Architecture:** 平台侧三层改动——认证面（authlib 依赖 + config 配置块 + MyappSecurityManager.oauth_user_info 覆写 + MyappAuthOAuthView 子类）、同步面（authentik_sync 客户端 + view_team hooks 接线 + flask 命令）、部署面（k8s LS 清单 + bootstrap_idp 脚本 + 菜单启用）。Authentik/LS 全部 mock 单测先行，环境受限档交付。

**Tech Stack:** Python 3.11 + unittest、authlib（新增）、FAB 4.3.7 AUTH_OAUTH、requests（Authentik Core API/LS API）、k8s manifest。

**Spec:** `docs/superpowers/specs/2026-12-29-labelstudio-authentik-sso-design.md`

## Global Constraints

- 铁律 8/11：同步失败/Authentik 不可达显式上抛（禁静默降级）；配置缺失启动即报错。
- SQLAlchemy 必须 1.4.x：装 authlib 后核对 `sqlalchemy.__version__`，或 `--constraint install/docker/requirements.txt`。
- 单代码文件 ≤1000 行：auth_oauth_custom.py、authentik_sync.py 各 <400 行。
- 凭据不入库：client_secret/AUTHENTIK_API_TOKEN 走 env/.env.local（不打印其值）；测试用假值。
- 不碰工作树 WIP（MEMORY.md、__issue.md、docs/测试用例/*、celerybeat-schedule.db）。
- commit 消息中文 Conventional Commits，结尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`；逐任务只 add 本任务产出文件。
- 测试命令（仓库 .venv）：
  - views 域：`bash -c 'set -a; source .env.local; set +a; .venv/bin/python -m unittest discover -s myapp/tests/views -t myapp/tests/views'`（或逐文件直跑）
  - 契约：`.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py`
  - 全量回归见 Task 8。

## Review Focus

1. **`/login/api/` 端点随 AuthDB 分支消失**（token 登录/k8s watch/集成脚本全断）→ Task 3 用例：AUTH_OAUTH 下端点存在且 token 登录行为与切换前一致。
2. **Authentik 不可达时组同步静默丢**（项目组建了、组没同步）→ Task 4/5 用例：非 2xx/连接异常 → raise，项目组 API 显式报错。
3. **同名 email 复用错人/误降级**（复用用户被 groups claim 降掉 Admin）→ Task 2 用例：复用行不自动降级（角色变更走平台管理），新建行按映射。
4. **项目组改名重建组**（uuid 漂移致 SCIM 组注册表断链）→ Task 4 用例：改名按组 uuid PATCH，不 DELETE+POST。
5. **SCIM 组→项目映射残留**（删项目组后 LS 侧映射行孤儿）→ Task 7 前置侦察步读 LS iam/models.py 的 on_delete 语义，按结果定补偿策略并测试。
6. **authlib 依赖污染**（SQLAlchemy 被升级）→ Task 1 验证步：安装后断言 `sqlalchemy.__version__.startswith('1.4')`。

---

### Task 1: authlib 依赖 + AUTH_OAUTH 配置块

**Files:**
- Modify: `install/docker/requirements.txt`（追加 authlib）
- Modify: `myapp/config.py`（AUTH 配置区追加 OAUTH_PROVIDERS/AUTH_ROLE_MAP/AUTHENTIK_* 配置块）
- Test: `myapp/tests/views/test_auth_oauth_config.py`（新）

**Interfaces:**
- Produces: config 键——`OAUTH_PROVIDERS`（list，authentik 条目：name/remote_app{server_metadata_url, client_id, client_secret, scope, client_kwargs{PKCE}}）、`AUTH_ROLE_MAP`（{'cube-admin': 'Admin'}，组名→FAB 角色）、`AUTHENTIK_BASE_URL`/`AUTHENTIK_API_TOKEN`（env，缺省空串）；依赖 authlib 入 requirements（版本 `authlib>=1.3`，注释注明 FAB 4.3.7 AUTH_OAUTH 需要）。

- [ ] **Step 1: 写失败测试**（test_auth_oauth_config.py，app 已创建后断言）

```python
class AuthOauthConfigTest(unittest.TestCase):
    def test_oauth_providers_authentik_entry_shape(self):
        # conf['OAUTH_PROVIDERS'][0]：name=='authentik'、remote_app 含 server_metadata_url/client_id/client_secret/scope、client_kwargs 含 code_challenge_method
    def test_auth_role_map_default_cube_admin(self):
        # conf['AUTH_ROLE_MAP'] == {'cube-admin': 'Admin'}
    def test_authentik_env_keys_registered(self):
        # conf['AUTHENTIK_BASE_URL']/['AUTHENTIK_API_TOKEN'] 存在（可空）
    def test_authlib_installed(self):
        # import authlib.integrations.flask_client 不抛 ImportError
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_auth_oauth_config.py'`
Expected: FAIL（ImportError/KeyError）

- [ ] **Step 3: 实现**——`uv pip install authlib`；requirements.txt 追加 `authlib>=1.3`（注释 FAB AUTH_OAUTH 依赖）；config.py 追加四配置块（AUTHENTIK_* 从 env 读、缺省空；AUTH_ROLE_MAP 注释说明组名→角色映射表，非 admin 一律不放行特权）

- [ ] **Step 4: 跑测试确认通过 + 依赖约束核对**

Run: 同 Step 2 命令 + `.venv/bin/python -c "import sqlalchemy; print(sqlalchemy.__version__)"`
Expected: PASS；sqlalchemy 输出 1.4.x

- [ ] **Step 5: Commit**

```bash
git add install/docker/requirements.txt myapp/config.py myapp/tests/views/test_auth_oauth_config.py
git commit -m "feat(auth): authlib 依赖与 AUTH_OAUTH 配置块(OAUTH_PROVIDERS/角色映射/Authentik env)"
```

---

### Task 2: MyappSecurityManager.oauth_user_info 覆写（JIT 供给 + 角色映射）

**Files:**
- Modify: `myapp/security.py`（MyappSecurityManager 类内追加 oauth_user_info 覆写，~60 行）
- Test: `myapp/tests/views/test_auth_oauth_userinfo.py`（新）

**Interfaces:**
- Consumes: Task 1 的 `AUTH_ROLE_MAP`；既有 `auth_user_remote_org_user`（security.py:339）、`AUTH_USER_REGISTRATION_ROLE`。
- Produces: `MyappSecurityManager.oauth_user_info(provider, resp) -> (str, dict)`——返回 (provider, userinfo) 并完成 JIT：userinfo['email'] 缺失 raise（显式）；按 email iexact 查既有用户——**复用行：不改角色不覆写 org**（防误降级）；新建：调 `auth_user_remote_org_user(username=email, org_name=userinfo.get('org') or '', password=None)` 后按 `AUTH_ROLE_MAP` 映射 groups claim（含 cube-admin → 追加 Admin 角色，否则不额外加；默认注册角色由 auth_user_remote_org_user 施加）。

- [ ] **Step 1: 写失败测试**（mock 用户模型 + app_context；fake provider）

```python
class OauthUserInfoTest(unittest.TestCase):
    def test_new_user_created_by_email_and_role_mapped(self):
        # userinfo {'email': 'x@tydic.com', 'groups': ['cube-admin']} → 新建用户 username==email、roles 含 Admin
    def test_existing_user_reused_without_role_change(self):
        # 库中已存在 email 用户（roles=[Gamma]）→ 复用同一行、roles 仍 [Gamma]（不因 groups 缺 cube-admin 而降级，也不加）
    def test_existing_admin_kept_when_claim_absent(self):
        # 既有 Admin 用户、userinfo 无 groups → roles 保持 Admin
    def test_missing_email_raises(self):
        # userinfo 无 email → raise（显式，不静默建空号）
    def test_org_claim_passed_to_remote_org_user(self):
        # userinfo {'org': '交付部'} 新建 → auth_user_remote_org_user 收到 org_name='交付部'
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_auth_oauth_userinfo.py'`
Expected: FAIL（oauth_user_info 是 FAB 默认实现，不建号不映射）

- [ ] **Step 3: 实现**——security.py MyappSecurityManager 内覆写 `oauth_user_info(self, provider, resp)`：`resp = super().oauth_user_info(provider, resp)`（拿 FAB 已解析的 userinfo dict）→ email 校验 → 查库复用/新建 → 角色映射（仅新建行施加 Admin 映射；复用行不动角色）→ 返回 (provider, resp)。建号 password 传 unusable（`generate_password_hash` 随机）但**新建行无密码登录语义**（AuthOAuth 用户视图不含密码字段，Task 3 顺带验证）

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。
Expected: PASS（5 用例）

- [ ] **Step 5: Commit**

```bash
git add myapp/security.py myapp/tests/views/test_auth_oauth_userinfo.py
git commit -m "feat(auth): oauth_user_info JIT 供给覆写(email 复用防误降级+groups 角色映射)"
```

---

### Task 3: MyappAuthOAuthView 子类（302 直跳 + /login/api/ 迁入）

**Files:**
- Create: `myapp/views/auth_oauth_custom.py`（<400 行）
- Modify: `myapp/security.py`（AUTH_OAUTH 分支 auth_view 指向自定义类；~1 行）
- Test: `myapp/tests/views/test_auth_oauth_view.py`（新）

**Interfaces:**
- Consumes: Task 2 的 oauth_user_info；FAB AuthOAuthView（security/views.py:602）。
- Produces: `MyappAuthOAuthView(AuthOAuthView)`——`login()` 覆写（provider=None 且未登录 → 302 `/login/authentik`；已登录 → index）；`@expose("/login/api/")` GET/POST 端点（**逻辑从 project.py:45-60 原样迁入**：token→find_user→login_user；行为与 AUTH_DB 版本逐字节一致）；AUTH_OAUTH 下 UserOAuthModelView edit 列不含 password（防旁路）。

- [ ] **Step 1: 写失败测试**（`@mock.patch.dict(os.environ, {'AUTH_TYPE': 'AUTH_OAUTH'})` 重建 app fixture；dev 下另起临时 app 实例防污染主 app）

```python
class AuthOauthViewTest(unittest.TestCase):
    def test_login_redirects_to_authentik(self):
        # GET /login/ 未登录 → 302 Location 含 /login/authentik
    def test_login_authenticated_goes_index(self):
        # 已登录 GET /login/ → 302 index
    def test_login_api_token_still_works(self):
        # POST /login/api/ {token: 有效token} → 200/登录成功（行为同 AUTH_DB 版）
    def test_login_api_invalid_token_fails_explicit(self):
        # 无效 token → 明确错误非 500
    def test_oauth_user_edit_view_has_no_password_field(self):
        # AUTH_OAUTH 下 useroauthmodelview edit_columns 不含 password（防旁路）
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_auth_oauth_view.py'`
Expected: FAIL（AUTH_OAUTH 分支仍用 FAB 标准 authoauthview：无 302 直跳、无 /login/api/）

- [ ] **Step 3: 实现**——auth_oauth_custom.py：MyappAuthOAuthView 子类（login 覆写 + /login/api/ 迁入，迁移代码对照 project.py:45-60 保证语义一致）；security.py AUTH_OAUTH 分支：`self.auth_view = MyappAuthOAuthView()`；AUTH_OAUTH 下 user view edit 列不含 password（按 auth_type 条件化，最小接线）

- [ ] **Step 4: 跑测试确认通过 + AUTH_DB 回归**

Run: 同 Step 2 + `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_auth_type_config.py'`
Expected: PASS（含 AUTH_DB 分支既有用例不回归）

- [ ] **Step 5: Commit**

```bash
git add myapp/views/auth_oauth_custom.py myapp/security.py myapp/tests/views/test_auth_oauth_view.py
git commit -m "feat(auth): AUTH_OAUTH 自定义视图(登录 302 直跳+login/api 迁入防端点消失)"
```

---

### Task 4: Authentik 组同步客户端（authentik_sync.py + flask 命令）

**Files:**
- Create: `myapp/utils/authentik_sync.py`（<400 行）
- Modify: `myapp/cli.py`（注册 `sync-authentik-groups` 命令，~15 行）
- Test: `myapp/tests/utils/test_authentik_sync.py`（新）

**Interfaces:**
- Produces（Task 5 消费，签名锁死）:
  - `get_client() -> AuthentikClient|None`（conf AUTHENTIK_BASE_URL/TOKEN 任一为空返回 None——调用方决定 skip 或报错）
  - `AuthentikClient.sync_group(project_name: str, member_emails: list[str]) -> None`——幂等：查 `GET /api/v3/core/groups/?name=cube-<name>`，已存在按组 **pk** `PATCH /api/v3/core/groups/<pk>/`（name 变更跟随）+ `POST /api/v3/core/groups/<pk>/add_user/`/`remove_user/` 对齐成员（按 email 逐查 users，缺失先建 user）；不存在 `POST /api/v3/core/groups/` 建组（name=cube-<name>）
  - `AuthentikClient.delete_group(project_name: str) -> None`——按 name 查到则 `DELETE /api/v3/core/groups/<pk>/`；查不到视为已删（幂等）
  - `sync_all_groups() -> None`——遍历 Project(type='org')+Project_User 全量对齐（flask 命令消费）
  - 错误语义：**请求异常/非 2xx → raise RuntimeError**（含项目组名与响应摘要）；命令执行时无 client 配置 → RuntimeError（铁律 11）
- Consumes: Task 1 的 `AUTHENTIK_BASE_URL`/`AUTHENTIK_API_TOKEN`。

- [ ] **Step 1: 写失败测试**（mock requests；不触真实网络）

```python
class SyncGroupTest(unittest.TestCase):
    def test_create_group_when_absent(self):
        # GET groups 返回空 → POST groups 一次，payload name=='cube-演示项目'
    def test_reuse_existing_group_by_pk(self):
        # GET 命中 → 不 POST，按 pk PATCH（改名场景）
    def test_members_added_and_removed_aligned(self):
        # 目标 [a@x,b@x] 现状 [b@x,c@x] → add a、remove c（按现状对齐，幂等）
    def test_member_user_created_when_missing(self):
        # add_user 前查 users 无 a@x → 先 POST users 建号
    def test_http_error_raises_with_project_name(self):
        # mock 500 → RuntimeError 且消息含项目组名
    def test_delete_group_idempotent(self):
        # 不存在 → 无 DELETE 调用不抛；存在 → DELETE 一次
    def test_missing_config_raises(self):
        # conf 无 AUTHENTIK_BASE_URL → RuntimeError
    def test_sync_all_groups_walks_projects(self):
        # mock 2 项目组+成员 → 2 次 sync_group（名称/邮箱正确）
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_authentik_sync.py'`
Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现**——authentik_sync.py（client 类 + 三函数，组名前缀常量 `GROUP_PREFIX='cube-'`；requests 超时 10s；`raise_for_status` 前置）；cli.py 注册 `sync-authentik-groups`（调 sync_all_groups，成功打印对齐统计）

- [ ] **Step 4: 跑测试确认通过**

Run: 同 Step 2。
Expected: PASS（8 用例）

- [ ] **Step 5: Commit**

```bash
git add myapp/utils/authentik_sync.py myapp/cli.py myapp/tests/utils/test_authentik_sync.py
git commit -m "feat(auth): Authentik 组同步客户端(幂等对齐/失败上抛/全量命令)"
```

---

### Task 5: view_team hooks 接线

**Files:**
- Modify: `myapp/views/view_team.py`（post_add/pre_update/pre_delete 与 Project_User 视图 post_add/post_delete 最小接线，~30 行）
- Test: `myapp/tests/views/test_team_authentik_sync.py`（新）

**Interfaces:**
- Consumes: Task 4 的 `authentik_sync.sync_group/delete_group/get_client`。
- Produces: 行为契约——项目组 post_add 后同步（组+成员）；pre_update 改名（name 变更才同步）；pre_delete 删组；Project_User post_add/post_delete 后同步成员。**同步异常向上传播**（API 显式报错，不吞）；`get_client()` 为 None（未配 Authentik）时 **skip 并 WARN**（开发期未接 Authentik 时平台功能不可被阻塞——WARN 可观测；与 Task 4 命令的显式报错区分：命令是主动运维动作，hooks 是业务路径）。

- [ ] **Step 1: 写失败测试**（mock get_client/client；app_context + 真实库建删 Project 行）

```python
class TeamAuthentikSyncTest(unittest.TestCase):
    def test_project_add_triggers_sync(self):
        # 建项目组 → sync_group 被调（名称/成员邮箱）
    def test_project_rename_triggers_sync(self):
        # 改名 → sync_group 被调新名
    def test_project_delete_triggers_delete_group(self):
        # 删 → delete_group 被调
    def test_member_add_remove_triggers_sync(self):
        # Project_User 增/删 → sync_group 被调（成员对齐）
    def test_sync_failure_propagates(self):
        # mock sync_group raise → 异常可见（不吞）
    def test_unconfigured_client_skips_without_error(self):
        # get_client() None → 项目组操作正常完成
```

- [ ] **Step 2: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_team_authentik_sync.py'`
Expected: FAIL（hooks 未接线，mock 断言无调用）

- [ ] **Step 3: 实现**——view_team.py 最小接线：`_sync_authentik(project)` 私有 helper（get_client 为 None → log.warning 并 return；否则 sync_group(name, emails)）+ 五处 hook 调用（成员邮箱取 Project_User join MyUser）；pre_update 比对 name 变更

- [ ] **Step 4: 跑测试确认通过 + views 域回归**

Run: 同 Step 2（既有 team 相关测试文件一并回归）
Expected: PASS（6 用例 + 既有回归）

- [ ] **Step 5: Commit**

```bash
git add myapp/views/view_team.py myapp/tests/views/test_team_authentik_sync.py
git commit -m "feat(auth): 项目组/成员 CRUD 接线 Authentik 组同步(失败上抛/未配置 WARN 跳过)"
```

---

### Task 6: LS k3s 部署清单 + 菜单启用

**Files:**
- Create: `install/kubernetes/label-studio/deployment.yaml`、`service.yaml`、`pvc.yaml`（按 install/kubernetes 现有目录惯例，可合并单文件）
- Modify: Istio virtual.yaml（/labelstudio/ 路由改指新 Service——实现时定位现文件）
- Modify: `myapp/views/home.py`（标注平台菜单 disable 去注释，~1 行）
- Test: `install/kubernetes/label-studio/validate_manifests.py`（PyYAML 解析 + 关键字段断言）

**Interfaces:**
- Produces: Deployment（image=registry.tydic.com/cube-studio/label-studio:latest、command label-studio-uwsgi、env：DJANGO_DB=postgresql、LABEL_STUDIO_HOST、POSTGRE_*（Secret 引用）、SECRET_KEY（Secret）、卷挂载 /label-studio/data→PVC）；Service clusterIP :8080；Istio /labelstudio/ 指向新 Service（名称/命名空间对齐现状代理配置）。

- [ ] **Step 1: 写验证脚本**（PyYAML 解析 + 关键字段断言：image/command/env 键/卷/PVC 引用；Service port 8080）

- [ ] **Step 2: 跑验证确认失败**

Run: `.venv/bin/python install/kubernetes/label-studio/validate_manifests.py`
Expected: FAIL（文件不存在）

- [ ] **Step 3: 实现**——三清单 + Istio 路由改指 + home.py 菜单启用（disable 注释移除，URL 沿用 /labelstudio/）

- [ ] **Step 4: 跑验证确认通过 + 平台回归（菜单）**

Run: 同 Step 2 + `.venv/bin/python myapp/tests/views/test_home_menu.py`
Expected: PASS（标注平台菜单出现且 url=/labelstudio/）

- [ ] **Step 5: Commit**

```bash
git add install/kubernetes/label-studio/ <istio virtual.yaml 路径> myapp/views/home.py
git commit -m "feat(label-studio): k3s 纳管部署清单(tydic 镜像/PVC/Istio 代理)与标注平台菜单启用"
```

---

### Task 7: LS IdP bootstrap 脚本

**Files:**
- Create: `install/kubernetes/label-studio/bootstrap_idp.py`（<300 行，requests）
- Test: `myapp/tests/utils/test_labelstudio_bootstrap.py`（新，mock LS API）

**Interfaces:**
- Produces: 幂等 bootstrap——读 env（LABEL_STUDIO_URL/AUTHENTIK_DISCOVERY_URL/OIDC_CLIENT_ID/OIDC_CLIENT_SECRET/SCIM_TOKEN/LS_ADMIN_TOKEN）→ 探活 GET /health → 组织 pk（默认 1）→ `PUT /api/iam/organizations/<pk>/idp/`（discovery_url/client_id/scopes='openid profile email groups'/use_pkce=true/default_role='annotator'/jit_enabled=true/client_secret/scim_token）→ 组→项目映射初始化（**前置侦察**：读 label_studio/iam/api.py:333 与 models.py 定映射 API 形态与删除级联语义——SCIM 组注册行删除时映射行是否 on_delete=CASCADE；若残留则本脚本增 `--cleanup-orphan-mappings` 参数）。重复执行=同值更新（LS PUT 幂等），不产生重复行。

- [ ] **Step 1: 前置侦察**（读 LS 仓库 iam/api.py:320-400 与 iam/models.py 的映射模型/FK on_delete）——产出映射 API 契约注记进脚本 docstring

- [ ] **Step 2: 写失败测试**（mock requests：健康检查失败显式报错/IdP PUT 幂等两次同 payload/scim_token 只写/映射初始化调用/缺 env 显式报错）

- [ ] **Step 3: 跑测试确认失败**

Run: `bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_labelstudio_bootstrap.py'`
Expected: FAIL（脚本不存在）

- [ ] **Step 4: 实现**——bootstrap_idp.py（--dry-run 参数打印将执行的请求不落网；错误语义：LS 不可达/非 2xx 显式报错退出非零）

- [ ] **Step 5: 跑测试确认通过**

Run: 同 Step 3。
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add install/kubernetes/label-studio/bootstrap_idp.py myapp/tests/utils/test_labelstudio_bootstrap.py
git commit -m "feat(label-studio): IdP bootstrap 脚本(discovery/client/scim_token 幂等写入+映射初始化)"
```

---

### Task 8: 全量回归 + 环境受限记档

**Files:**
- Modify: `docs/功能核查/03-缺口清单.md`（L45-1/L45-8 注记更新：LS 纳管/统一认证代码已交付、真实联调待 Authentik 部署——🟡 环境受限档，不翻占位）

**Interfaces:**
- Consumes: Task 1-7 全部产出。

- [ ] **Step 1: 全量回归**

Run（依次，全部须 PASS）:
```bash
.venv/bin/python myapp/tests/admin/test_init_job_template_seeds.py
bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/views/test_home_menu.py && .venv/bin/python myapp/tests/views/test_auth_type_config.py && .venv/bin/python myapp/tests/views/test_auth_oauth_config.py && .venv/bin/python myapp/tests/views/test_auth_oauth_userinfo.py && .venv/bin/python myapp/tests/views/test_auth_oauth_view.py && .venv/bin/python myapp/tests/views/test_team_authentik_sync.py && .venv/bin/python myapp/tests/utils/test_authentik_sync.py && .venv/bin/python myapp/tests/utils/test_labelstudio_bootstrap.py'
bash -c 'set -a; source .env.local; set +a; .venv/bin/python tests/phase1_dataset_check.py'
bash tests/run_sh_test.sh
```
Expected: 全部 PASS（既有回归锁定 AUTH_DB 分支/平台主链路不破）

- [ ] **Step 2: 记档**——03-缺口清单 L45-1/L45-8 行尾注记（"统一认证纳管实现已交付 commit 范围，环境受限档：真实联调待 Authentik 服务部署就绪"）；联调入口说明（Authentik 地址/凭据就绪后跑 bootstrap_idp.py + 验收 A1-A9）

- [ ] **Step 3: Commit**

```bash
git add docs/功能核查/03-缺口清单.md
git commit -m "docs: LS 纳管+Authentik 统一认证实现记档(环境受限档，联调待部署)"
```
