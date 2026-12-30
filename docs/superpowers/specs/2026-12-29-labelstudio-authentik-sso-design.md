# Label Studio 集成 + Authentik 统一认证 设计

> 日期：2026-12-29。任务性质：设计（实现立项依据）。用户裁决已定：Authentik 做统一认证底座，平台与 Label Studio（下称 LS）都是它的 OIDC 子系统；单组织 + 平台项目组→Authentik 组→LS SCIM 组映射；一批全做；Authentik 已有部署只做接入。
> 相关基线：`docs/功能核查/11-缺口需求设计/01-数据集.md` D9（LS 算子桥/预标注代理已实现）、`03-缺口清单.md` L45-1/L45-8（LS 外置口径——本设计将其升级为内网纳管部署）、`10-遗留问题处理记录.md`（wechat 先例：标准协议对接）。

## 1. 意图与为什么

平台当前「标注平台」是外置口径：Istio 代理指向外部 LS、菜单 disable、账号体系互不相通（LS 自注册、平台登录用户无法免登录进入）。本设计把 LS 纳管为平台子系统，并用 Authentik 把平台、LS 的账号/组织统一起来：

- 用户一处登录（Authentik），平台与 LS 均免二次认证；
- 平台项目组与 LS 标注可见性一一对应（项目组→Authentik 组→SCIM→LS 组→项目映射），标注权限治理回到平台；
- 复用 LS 定制版已就绪的标准协议面（OIDC RP + SCIM 2.0 Server + IdP 管理 API），平台/LS 侧零协议自研。

## 2. 目标 / 非目标 / 反目标

**目标**
- G1 平台登录切 Authentik（OIDC），交互式登录全部经 Authentik；API 认证链路（Authorization header JWT/username|token、/login/api/ token、k8s watch/集成脚本）保留兼容不破。
- G2 平台项目组 CRUD/成员变更自动同步 Authentik 组；Authentik SCIM Provider 推用户/组进 LS；LS「SCIM 组→项目」映射初始化后标注可见性随平台项目组。
- G3 LS 纳管部署：tydic 镜像 Deployment+Service+持久化，Istio 代理 /labelstudio/ 复用，「标注平台」菜单启用。
- G4 存量平台用户按 email 迁移复用（迁移期双轨：已迁移用户走 OIDC 复用既有 FAB 行，未迁移用户仍可 API/密码登录）。

**非目标**
- 不做平台多租户（G1-6 占位裁决不翻案）。
- 不改平台内 RBAC/项目组权限语义（G1-1 灰度矩阵、Project_User 角色维持现状；统一认证只解决「登录」，不改变平台内授权）。
- 不改 LS 定制版源码（其 IAM/OIDC/SCIM 面已就绪；若联调发现 LS 侧缺陷，属 LS 仓库新任务，不在本设计范围）。

**反目标**
- 平台侧零协议自研：不写 OIDC Provider、不写 SCIM Server、不写 LS 侧 IdP 逻辑——协议面全部由 Authentik（OP/SCIM 出向）与 LS（RP/SCIM 入向）承载。
- 同步链不允许静默降级：平台→Authentik 组同步失败必须显式报错（铁律 8），禁止「同步失败但项目组照常创建」的假成功。
- 不破坏 API 兼容：header/JWT/token 三条自动化认证链路切换后必须回归全绿（k8s watch 组件、phase1 集成脚本、D9 label-studio 算子）。

## 3. 约束

- FAB 4.3.7：AUTH_OAUTH 走 **authlib**（`from authlib.integrations.flask_client import OAuth`，manager.py:269 延迟 import，仅 AUTH_OAUTH 触发）——**venv 现无 authlib，需新增依赖**（`uv pip install authlib`，纯 Python+cryptography，与 SQLAlchemy 1.4 约束无冲突）；配置键 `OAUTH_PROVIDERS`（authlib remote_app 参数形态，`server_metadata_url` 即 OIDC discovery）；视图 AuthOAuthView（security/views.py:602）：`/login/`（无 provider）渲染 OAuth 按钮页、`/login/<provider>` 跳 authorize、回调 `/oauth-authorized/<provider>`；`oauth_user_info` 是 **SecurityManager** 方法（get_oauth_user_info，manager.py:281 接入点），建号/复用逻辑在 AuthOAuthView 的 oauth_authorized 流程内。
- LS 定制版 IdP API 契约（label_studio/iam/api.py）：`PUT /api/iam/organizations/<pk>/idp/` 收 discovery_url/client_id/scopes/use_pkce/default_role/jit_enabled，密钥只写不读（client_secret/scim_token 留空=保持）；OIDC 走标准 discovery（authorization/token/userinfo/jwks 四端点，iam/oidc_discovery.py）；SCIM 端点 `scim/v2/Users|Groups`（Bearer token 定位组织）；JIT 供给按 **email** 复用/建号（oidc_provisioning.py:89-99）。
- LS 部署：镜像 `registry.tydic.com/cube-studio/label-studio:latest`（OCI manifest 已验）；容器入口 `label-studio-uwsgi` + nginx 侧车（docker-compose.local.yml 先例）；DJANGO_DB 用内网 PG 实例（.env.local VECTOR_DB_* 已在跑 LS 库）。
- Authentik：已有部署（地址/管理员凭据运行时提供）；需具备 SCIM Provider 能力（2024.x+）；平台调其 Core API（/api/v3/core/groups/、/users/）需 API token（运行时配置）。
- 平台模块化铁律：单文件 ≤1000 行——OAuth 视图/同步器放新模块，不改崩 view_team.py。

## 4. Approaches（已裁决，记录取舍）

| 方案 | 取舍 | 结论 |
|---|---|---|
| A. 平台自建 OP（Authlib）+ 平台直推 SCIM | 两方架构零新组件，但 OP 安全面自担、每接新系统重复建设 | 弃 |
| B. Authentik 中间 IdP + 平台自建同步器（B2） | 统一认证底座可复用；平台→Authentik 同步器仍要写 | **选**（用户裁决：登录直接用 Authentik，平台/LS 都是其子系统） |
| C. 渐进（A 先行，Authentik 后补） | LS 侧迁移成本低，但违背统一认证战略 | 弃 |

## 5. 总体架构

```
Authentik（用户/组唯一事实源，已有部署）
  ├─ OIDC Provider「cube-studio」 → 平台（FAB AUTH_OAUTH，code+PKCE，claim→FAB 角色）
  ├─ OIDC Provider「label-studio」→ LS（组织级 IdP：discovery 指向 Authentik，claim→LS 角色，JIT 建号）
  └─ SCIM Provider（outbound，组过滤 cube-*）→ LS scim/v2/Users|Groups
cube-studio 平台
  ├─ 登录：302 → Authentik authorize（交互式）；API 兼容层保留（header JWT/token）
  └─ 组同步器：项目组/成员 CRUD → Authentik Core API（组 cube-<project>，成员对齐）
Label Studio（k3s 纳管，tydic 镜像）
  ├─ OIDC RP（已有）：组织级登录按钮 → Authentik → JIT 供给（email 复用）
  ├─ SCIM Server（已有）：收 Authentik 推送的用户/组注册表
  └─ 组→项目映射（已有 API）：SCIM 组 ↔ 标注项目可见性
```

## 6. Authentik 侧配置（运维步骤，设计文档化）

1. **OIDC Provider「cube-studio」**：authorization code + PKCE；redirect URI = 平台 `/oauth-authorized/authentik`（FAB 回调）；scopes=openid profile email + 自定义 scope/claim `groups`（property mapping 输出用户组名列表，供平台角色映射）；client secret 入 `.env.local`（不入库）。
2. **OIDC Provider「label-studio」**：redirect URI = `https://<LS入口>/oidc/<org_pk>/callback/`（组织 pk 部署时确定，见 §8；**LS iam.urls 经 `re_path(r'^', include(...))` 空前缀挂载，oidc 路由是相对路径**——最终 URL 无 /iam 前缀）；scopes=openid profile email + groups claim（LS claim→角色映射用）；client secret 供 §8 写入 LS IdP 配置。
3. **SCIM Provider（outbound）**：URL=`https://<LS入口>/scim/v2/`（同空前缀结论：scim_views 路由相对路径 `scim/v2/Users|Groups`）；Token=运行 `label-studio iam_scim_token` 生成（Bearer）；组过滤 `cube-*`；默认即时推送+周期全量。
4. **组规划**：平台项目组 → Authentik 组 `cube-<project.name>`（前缀防冲突+可识别）；用户→userName=email。

## 7. 平台侧接入设计

### 7.1 登录切 Authentik（G1）

- config：`AUTH_TYPE=AUTH_OAUTH`（env）+ `OAUTH_PROVIDERS` 增 `authentik`（name/remote_app：server_metadata_url=Authentik discovery、client_id/secret、scope、PKCE）；G1-3 的 AUTH_TYPE_MAP/register_views 分派已就绪（AUTH_OAUTH → useroauthmodelview/authoauthview）。
- 自定义面（两处）：
  - **MyappSecurityManager.oauth_user_info 覆写**（既有子类，manager.py:281 接入点）：从 userinfo 取 email → 复用平台既有 `auth_user_remote_org_user(username=email, org_name=...)` 建号/复用（**email 相同即复用既有行**——存量用户自动"迁移"，密码 hash 保留、API 认证不破）；org 字段按可选 claim（无则空）；角色映射：userinfo `groups` claim 含 `cube-admin` → FAB Admin，否则 `AUTH_USER_REGISTRATION_ROLE`（Gamma）——映射表进 config（`AUTH_ROLE_MAP`：claim 组名→FAB 角色，可扩展）。注记：FAB 内建 `AUTH_ROLES_SYNC_AT_LOGIN`+`AUTH_ROLES_MAPPING`（userinfo roles claim）为备选，主推 groups claim 自定义映射（同一 claim 兼供 LS 侧 claim→角色映射）。
  - **`MyappAuthOAuthView(AuthOAuthView)` 子类**（新增 `myapp/views/auth_oauth_custom.py`，<400 行）：① `login()` 覆写——provider=None 分支 302 → `/login/authentik`（"直接跳"）；② **迁入 `/login/api/` token 登录端点**——该端点现定义在 `Myauthdbview`（project.py:45-60，AuthDB 分支视图），切 AUTH_OAUTH 后 AuthDB 视图不再注册、端点随分支消失，必须搬进本子类（`@expose("/login/api/")` 逻辑原样迁移，find_user token 链路不变）——这是 API 兼容的关键迁移点。
- **API 兼容层**：`load_user_from_header`（__init__.py:275、security.py:258 的 JWT/username|token）与 header 认证链路零改动；OIDC JIT 建号设 unusable password 但复用行保留原 hash。
- **双轨语义澄清**：交互式登录全部经 Authentik（无密码交互入口）；密码形态仅在 API/header 旁路保留（服务账号/自动化）。存量用户迁移 = Authentik 侧按 email 建号，首次 OIDC 登录自动复用 FAB 行；用户管理页/UserCenter 的密码编辑按 AUTH_TYPE 条件化隐藏（OAuth 用户无密码，防旁路）。
- 依赖：**新增 authlib**（FAB 4.3.7 AUTH_OAUTH 的延迟 import 依赖，venv 现无）。

### 7.2 项目组→Authentik 组同步器（G2）

- 新模块 `myapp/utils/authentik_sync.py`（<400 行）+ 消费点最小接线：
  - 组命名：`cube-<project.name>`（name 变更时跟随 rename：按组 uuid 更新，不重建）。
  - 操作映射：项目组创建→POST /api/v3/core/groups/（name 幂等：已存在则复用）；项目组更新（改名）→PATCH；项目组删除→DELETE（组被 SCIM 引用时按 Authentik 语义处理）；Project_User 增/删→组 users 字段 PATCH 增删成员。
  - 挂点：`view_team.py` post_add/pre_update/pre_delete 与 Project_User 视图 post_add/post_delete（现状 hook 已存在：view_team.py:224/162/331/361——最小接线）；**同步失败语义**：Authentik 不可达/非 2xx → raise 上抛（铁律 8），项目组操作报错并提示重试；幂等重入（同名组复用、成员增删按现状对齐）。
  - 初始全量：管理命令 `flask sync-authentik-groups`（幂等全量：遍历 type=org 项目组建组+按 Project_User 对齐成员），部署时执行一次；后续增量走 hooks。
  - 配置：`AUTHENTIK_BASE_URL`/`AUTHENTIK_API_TOKEN`（env/.env.local，token 不入库）。
- 平台内权限不受影响：Project_User 仍是平台侧授权真源（RBAC/算力/挂载消费不变）；Authentik 组仅服务 LS 标注可见性。

### 7.3 LS 纳管部署（G3）

- `install/kubernetes/` 新增 label-studio 清单（Deployment：镜像 registry.tydic.com/cube-studio/label-studio:latest、command label-studio-uwsgi、env DJANGO_DB=postgresql + 内网 PG 连接、SECRET_KEY 持久化进 Secret、PVC 持久化 /label-studio/data；Service clusterIP :8080）+ Istio 代理（virtual.yaml 既有 /labelstudio/ 路由改指该 Service，host 规则保留）。
- 平台菜单：home.py「标注平台」菜单 disable 去注释（外置口径升级为纳管），入口 URL 沿用 /labelstudio/。
- **LS 子路径部署**：Istio /labelstudio/ 子路径要求 LS 侧 `LABEL_STUDIO_HOST`（或 FORCE_SCRIPT_NAME）配置对齐，SPA 路由与 Django 前缀需在部署清单处理（LS 官方子路径先例；实现时按镜像实际行为验证静态资源与 API 路径）。
- 域名/入口：经平台同域名 Istio（与 D9 集成脚本的 LABEL_STUDIO_HOST 语义对齐；dev 环境指向 k3s NodePort/端口转发或宿主机已跑实例 8090，实现时按环境定）。

### 7.4 LS IdP 初始化（一次性 bootstrap，脚本化）

- 部署脚本 `install/kubernetes/label-studio/bootstrap_idp.py`（幂等）：
  1. 探 LS 就绪（/health）；取组织 pk（单组织，默认 1）；
  2. `PUT /api/iam/organizations/<pk>/idp/`：discovery_url=Authentik `/.well-known/openid-configuration`、client_id/secret（§6-2）、scopes 含 groups、use_pkce=true、default_role=annotator、jit_enabled=true；
  3. `PUT scim_token`（§6-3 生成的 Bearer）——SCIM 使能；
  4. 组→项目映射初始化：实现时按 LS 组映射 API 形态配置（api.py:333 附近，scim_group_display→project）。
- 幂等：重复执行 = 更新同值，不产生重复行。

## 8. 登录流（用户可见行为）

1. 用户打开平台 → 302 → Authentik 登录（已有会话则直接回）→ 平台 JIT 建号/复用 → 正常使用。
2. 平台内点「标注平台」→ /labelstudio/ → LS 未登录 → LS 登录页点组织级 OIDC 登录（`/oidc/<org_pk>/login/`）→ Authentik（已有会话免密）→ 回 LS（email 复用或 JIT 建号）→ 可见项目 = 所在项目组映射的组。
3. 自动化/集成脚本：Authorization header / token 登录——行为与切换前逐字节一致（回归验收项）。交互式密码登录无入口（双轨语义见 §7.1）。

## 9. 验收标准

| # | 场景 | 预期 |
|---|---|---|
| A1 | 平台交互登录 | 打开平台跳 Authentik，登录后回平台；未迁移 email 首登自动复用既有 FAB 用户（角色/项目组成员关系不变） |
| A2 | 角色映射 | Authentik `cube-admin` 组成员登录后为平台 Admin（菜单/权限同现状 admin）；普通用户为 Gamma（RBAC 灰度开启时按矩阵） |
| A3 | API 兼容回归 | header JWT/username\|token、/login/api/ token、k8s watch 组件、phase1 集成脚本、D9 算子全部照常（回归套件） |
| A4 | 组同步 | 平台建项目组 → Authentik 出现 cube-<name> 组；加/删成员 → 组成员跟随；改名 → 组跟随；删项目组 → 组删除 |
| A5 | 同步失败语义 | Authentik 不可达时项目组创建显式报错（非静默）；恢复后重试成功 |
| A6 | SCIM→LS | Authentik 用户/组推入 LS（scim/v2）；LS 用户表出现平台用户（email） |
| A7 | 标注可见性 | 配置组→项目映射后，项目组成员在 LS 可见对应标注项目，非成员不可见 |
| A8 | LS 单点 | 平台登录态下进 LS 完成一次 OIDC 点击登录后免密（Authentik 会话复用）；后续访问免登录 |
| A9 | 部署回归 | 平台其余功能回归全绿（功能核查六域 633 测试 + 集成脚本）；LS 菜单可用 |

环境受限注记：A6-A8 需 Authentik 地址/凭据与 LS 内网部署就绪后联调；单测用 mock Authentik API/LS API 先行（铁律：配置面+mock 单测先行）。

## 10. 留给实现者的决策（实现期定，不阻塞设计）

- Authentik 版本核实（SCIM Provider 需 2024.x+；若缺则升级或 SCIM 改平台直推——后者回归路线 A 的 SCIM 客户端，仅此子项）。
- LS 组→项目映射 API 的具体字段形态（实现时读 api.py:333 区域）；**删除项目组的级联语义核实**：平台删组 → Authentik 删组 → SCIM 删 LS 组注册行，LS 侧组→项目映射行是否随注册行级联清理（若残留需同步器补偿或 bootstrap 定期清理，实现时读 LS iam/models.py 的 FK/on_delete 定）。
- LS 子路径（/labelstudio/）的 LABEL_STUDIO_HOST/FORCE_SCRIPT_NAME 配置值（按镜像实际行为验证）。
- dev 环境 LS 入口（k3s NodePort vs 宿主机 docker 实例 8090）——dev 联调用已跑的 docker-compose.local 实例可先行，生产清单同时交付。
- `cube-admin` 组名/角色映射表按组织实际调整（config 化）。
- authlib 安装需核对版本与 FAB 4.3.7 兼容性（FAB 依赖约束以 requirements 为准，`--constraint install/docker/requirements.txt`）。
