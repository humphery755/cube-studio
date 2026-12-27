# notebook SSH 跳板机（G4-9）

单端口 SSH 跳板：平台内上千 notebook 每台独立 SSH_PORT + 独立 external service 暴露，
在防火墙/ingress 只开放单端口受限网络形态下不可达。跳板用一个固定 NodePort 承载全部 notebook 的
SSH 访问：客户端以 `ssh <notebook名>-<owner>@<跳板IP> -p <NodePort>` 登录，跳板按登录用户名查
notebook 表校验归属，转发至该 notebook 的 SSH_PORT 集群内 Service，实现端到端 SSH（notebook 侧 sshd
完成真实认证，跳板只做路由与归属治理，不感知会话内容）。

## 架构

```
ssh <notebook名>-<owner>@跳板IP -p 30022
        │  sshd 认证（跳板 OS 账号 = <notebook名>-<owner>，由 router.py sync-users 同步）
        ▼
   ForceCommand → router.py forward %u
        │
        ▼  校验归属：notebook 存在 + owner 匹配 + status!=offline，否则拒绝并记日志
   exec nc <name>-external.<namespace>.svc.cluster.local:<SSH_PORT>
        ▼
   notebook sshd（root / notebook 自身密码，端到端加密）
```

- 非本仓 notebook / 非本人归属 / notebook 不存在或已删除 / 未运行(offline)：`router.py` 显式拒绝（非零退出）并记录 WARN 日志。
- notebook 删除后其 DB 行不存 → 对应路由立即失效。
- 跳板自身经 k8s Service（`notebook-jumpserver.infra`）访问各 notebook 的 `-external` service，集群内网可达。

## 文件说明

| 文件 | 作用 |
|---|---|
| `router.py` | 路由层：`parse_username` / `resolve_route` / `compute_ssh_port`（纯函数）+ `route`/`forward`/`sync-users` 子命令；仅依赖标准库 + pymysql |
| `sshd_config` | sshd 配置：`ForceCommand ... forward %u`，禁端口转发/agent 转发 |
| `entrypoint.sh` | 容器入口：生成 host key、供同步跳板账号、启动 sshd |
| `Dockerfile` | 通用 sshd 基础镜像（ubuntu22.04 + openssh-server + nc + pymysql） |
| `deployment.yaml` | Deployment（configmap 挂载 router/sshd_config，Secret 注入 DB/口令） |
| `service.yaml` | Service 固定 NodePort（默认 30022） |
| `configmap.yaml` | Secret（DB 连接 + 跳板口令）；router.py/sshd_config 经 kustomize configMapGenerator 直接生成 |
| `kustomization.yaml` | kustomize 入口 |

## 部署

```bash
# 1. 构建 sshd 镜像（需联网拉 ubuntu 基础）
docker build --network=host -t ccr.ccs.tencentyun.com/cube-studio/jumpserver-sshd:ubuntu22.04 .

# 2. 填充 Secret（configmap.yaml 的 stringData，本地管理不入库）
#    关键：db-host/db-user/db-passwd/db-name 指向平台元数据库；password=跳板机 ssh 登录口令

# 3. 应用（router.py/sshd_config 由 configMapGenerator 从本目录文件生成，改后重新 apply -k . 即可）
kubectl apply -k install/kubernetes/jumpserver/

# 4. 验证
kubectl get po -n infra -l app=notebook-jumpserver
kubectl logs -n infra deploy/notebook-jumpserver --tail=50
```

## 客户端连接

```bash
# 登录名为 <notebook名>-<owner>（owner 取最后一段，notebook 名本身可含 -）
ssh -p 30022 <notebook名>-<owner>@<任一NodeIP>
# 示例：notebook 名为 demo-a1、归属用户 he
ssh -p 30022 demo-a1-he@192.168.1.10
```

跳板 sshd 认证通过后，`router.py forward` 校验归属并 `nc` 转发至 notebook sshd；notebook 侧使用其既有
root 口令（`init.sh` 设置的 `root:cube-studio`，可自行改密）完成真实登录，会话对跳板端到端加密、跳板不可见。

## 运维

- **同步账号**：`entrypoint.sh` 启动时跑 `router.py sync-users` 按 notebook 表批量创建/补齐 OS 账号
  （`<notebook>-<owner>`，nologin 化由 sshd ForceCommand 约束为纯转发）。
- **路由日志**：跳板 `DENIED`/转发目标记录在 pod 日志（`kubectl logs`），归属治理有审计面。
- **端口耗尽场景**：即使 notebook 因端口耗尽未能创建 external service（平台 flash「端口已耗尽，ssh连接notebook请通过跳板机连接」），
  只要平台 DB 记录存在且 SSH_PORT 计算可得出，跳板仍可路由；SSH_PORT 计算与平台 `reset_theia` 的
  `meet_ports[1]` 同口径（`NOTEBOOK_PORT` 表达式 + `BLACK_PORT` 黑名单跳过）。

## 环境受限注记

跳板连通 notebook 依赖集群内 pod/Service 网络与 notebook 自身 sshd 正常运行，属于部署运行态验证（需真实集群），
功能批次内以路由层单测（`myapp/tests/views/test_jumpserver_router.py`）+ 部署制品交付，联调待集群环境。