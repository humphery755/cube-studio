# Lago 计量计费平台（WP-B1 账单/发票/预付钱包）

选型结论（对比 Kill Bill）：[Lago](https://www.getlago.com)（开源计量计费平台，API v1，
官方仓库 `getlago/lago-api`，许可证 AGPL-3.0，作为独立服务经 HTTP 调用不链接进平台代码）——
原生提供预付钱包（wallets / wallet_transactions）与一次性发票（invoices），REST API v1 简洁；
Kill Bill（Apache-2.0）以订阅计费为中心，需 Postgres + RabbitMQ + Kaui 且预付余额需插件支持，与本平台
「预付充值 + 发票申请」场景匹配度低，未选。

平台侧客户端：`myapp/utils/billing/lago.py`（`customers` / `wallets` / `wallet_transactions` / `invoices`）。

## 部署

### dev / 快速验证：官方 docker-compose（推荐）

```bash
git clone https://github.com/getlago/lago-api.git && cd lago-api
# 官方 compose 起 api/worker/front/postgres/redis，前端 http://localhost:3001 注册组织并生成 API Key
docker compose up
```

### k8s

```bash
kubectl apply -f install/kubernetes/lago/lago.yaml   # 部署前替换 lago-secrets 里的 RSA 私钥/密钥
```

## 平台配置（config.py / 环境变量）

| 键 | 说明 |
| --- | --- |
| `LAGO_API_URL` | Lago API 地址，如 `http://lago-api.lago.svc:3000`（官方云 `https://api.getlago.com`） |
| `LAGO_API_KEY` | Lago 组织 API Key（Bearer） |
| `BILLING_CURRENCY` | 计费币种，默认 `CNY`（需与 Lago 组织/客户币种一致） |

## 职责边界（单一真源）

- **发票**：Lago 为唯一真源。平台 `invoice` 表只保留申请/审批流；管理员通过申请时调用
  `POST /api/v1/invoices` 在 Lago 开具一次性发票，发票号写回 `invoice.expand`；
  `GET /invoice_modelview/api/lago_invoices` 代理查询 Lago 发票列表。
- **预付余额**：平台预付余额真源保留本地账本（`MyUser.balance` + `bill` 表，理由见
  `myapp/utils/billing/__init__.py`：扣减需与本地业务状态同事务 + 行锁，§5.0 计费基础与租赁计费默认
  后端共用该账本）。配置 Lago 后，充值入账/余额支付会同步镜像 Lago 钱包流水
  （`POST /api/v1/wallet_transactions`：`paid_credits` / `voided_credits`，metadata 记订单号/账单号）用于对账。
- **充值订单**：本地 `bill` 表只存订单与幂等记录（订单号 `RC`+时间戳+6 位随机），
  支付渠道走官方 SDK（`wechatpayv3` / `alipay-sdk-python`），入账唯一出口 `recharge.settle_order`。

## 边界

- Lago 为外部服务，本仓库交付客户端 + 部署清单 + mock 单测；未在无 Lago 环境联调。
- 发票开具依赖 Lago 配置（未配置时审批显式报错）；钱包同步仅在 `LAGO_API_URL`/`LAGO_API_KEY`
  均配置时生效（`/account` 返回 `lago_enabled` 标志）。
