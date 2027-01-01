# Superset 覆盖配置（Helm chart 的 configOverrides 追加到 superset_config.py 末尾）
#
# 用法（见同目录 README.md）：
#   helm upgrade --install superset superset/superset -n superset -f values.yaml \
#     --set-file configOverrides.cube_studio=./superset_config.py
#
# 环境变量（在 values.yaml 的 extraSecretEnv 中提供）：
#   CUBE_GUEST_TOKEN_JWT_SECRET  guest token 签名密钥（必填，缺失启动即 KeyError 显式失败）
#   CUBE_GUEST_ROLE_NAME         guest 角色名（默认 Public；建议新建仅含嵌入看板读取权限的角色）
#   CUBE_HOST_ORIGIN             平台前端 origin（allow_domains / CORS）

import os

# EMBEDDED_SUPERSET：开启仪表盘嵌入（guest token）；保留 chart 已写入的其它 feature flag
FEATURE_FLAGS = {**globals().get("FEATURE_FLAGS", {}), "EMBEDDED_SUPERSET": True}

# guest 用户权限取该角色；默认 Public，可用 CUBE_GUEST_ROLE_NAME 指向专用只读角色
GUEST_ROLE_NAME = os.environ.get("CUBE_GUEST_ROLE_NAME", "Public")
# guest token 签发校验（HS256），密钥必须由部署方注入，缺失即启动报错
GUEST_TOKEN_JWT_ALGO = "HS256"
GUEST_TOKEN_JWT_SECRET = os.environ["CUBE_GUEST_TOKEN_JWT_SECRET"]
# guest token 有效期（秒）；平台每个 widget 请求现场签发，短有效期足够
GUEST_TOKEN_JWT_EXP_SECONDS = int(os.environ.get("CUBE_GUEST_TOKEN_JWT_EXP_SECONDS", "300"))

# 平台前端跨域嵌入
ENABLE_CORS = True
CORS_OPTIONS = {
    "supports_credentials": True,
    "allow_headers": ["*"],
    "origins": [os.environ.get("CUBE_HOST_ORIGIN", "*")],
}

# 嵌入的仪表盘只需要读权限：guest 角色不授予 can explore（避免编辑入口）
