#!/usr/bin/env python3
"""Authentik 侧 Provider 幂等配置脚本（cube-studio / label-studio 集成运维入口）。

对应设计文档 docs/superpowers/specs/2026-12-29-labelstudio-authentik-sso-design.md §6：
  1. OIDC Provider「cube-studio」：authorization code + PKCE，redirect URI = 平台 /oauth-authorized/authentik；
     另登记登出回跳地址（redirect_uri_type=logout，缺省由回调推导为平台 /login/）供 RP-initiated logout，
     invalidation_flow 用 default-invalidation-flow（含 User Logout Stage，真正结束 Authentik 会话）；
  2. OIDC Provider「label-studio」：redirect URI = LS /oidc/<org_pk>/callback/；
  3. SCIM Provider（outbound，可选）：URL = LS /scim/v2/，组过滤 cube-*（--scim-url/--scim-token 提供时创建）；
  4. 自定义 scope「groups」：property mapping 输出用户组名列表（平台角色映射 + LS claim→角色映射共用）。

幂等语义：同名 Provider/Application/Scope 已存在则更新同值，不产生重复行。
client_secret 仅创建时写入（Authentik 只写不回读），本脚本生成并输出一次；
--print-secrets 输出明文（默认脱敏显示）。重复执行不覆盖已存 secret（PATCH 不传该字段）。

用法：
  AUTHENTIK_API_TOKEN=<token> python3 setup_providers.py \
      --cube-redirect http://localhost:8080/oauth-authorized/authentik \
      --ls-redirect 'http://localhost:8090/oidc/1/callback/' \
      [--cube-logout-redirect http://localhost:8080/login/] \
      [--scim-url https://<ls>/scim/v2/ --scim-token <bearer>] [--print-secrets]
"""

import argparse
import json
import os
import secrets
import string
import sys
import urllib.parse
import urllib.request

BASE_URL = os.getenv("AUTHENTIK_BASE_URL", "http://192.168.99.38:2080").rstrip("/")
API_TOKEN = os.getenv("AUTHENTIK_API_TOKEN", "")

# 默认 authorization flow（新装即存在）：隐式同意，登录即授权
DEFAULT_AUTH_FLOW_SLUG = "default-provider-authorization-implicit-consent"
# 默认登出 flow（2026.x OAuth2 Provider 必填）：provider 缺省（仅显示「You've logged out of …」提示页）
DEFAULT_INVALIDATION_FLOW_SLUG = "default-provider-invalidation-flow"
# 平台全量登出（RP-initiated logout）用的 invalidation flow：含 default-invalidation-logout
# User Logout Stage，才会真正结束 Authentik 会话（否则回跳 /login/ 被静默重登）
FULL_LOGOUT_INVALIDATION_FLOW_SLUG = "default-invalidation-flow"
# 默认签名 key（新装自带 self-signed）
DEFAULT_KEY_NAME = "authentik Self-signed Certificate"

GROUPS_SCOPE_EXPRESSION = (
    "return list(request.user.groups.values_list(\"name\", flat=True))"
)

# SCIM 用户映射：userName=email（LS 侧按 email 复用账号；默认映射用 username 会
# 为 akadmin 这类 username≠email 的账号在 LS 建重复行）
CUSTOM_SCIM_USER_EXPRESSION = (
    "# cube-studio 集成：userName=email，LS 侧按 email 复用既有账号\n"
    "return {\n"
    "    \"userName\": request.user.email,\n"
    "    \"active\": request.user.is_active,\n"
    "}\n"
)


def _api(method, path, body=None, params=None):
    """调用 Authentik API，非 2xx 上抛（铁律 8/11：系统错误显式失败）。"""
    url = f"{BASE_URL}/api/v3{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Authorization": f"Bearer {API_TOKEN}",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Authentik API {method} {path} -> {e.code}: {detail}") from e


def derive_logout_redirect(cube_redirect):
    """平台登录页（post_logout_redirect_uri）：回调地址去掉 /oauth-authorized/<provider> 后接 /login/。"""
    if "/oauth-authorized/" not in cube_redirect:
        raise RuntimeError(
            f"无法由 --cube-redirect 推导登出回跳地址（需显式 --cube-logout-redirect）: {cube_redirect}")
    return cube_redirect.rsplit("/oauth-authorized/", 1)[0].rstrip("/") + "/login/"


def _find_by_name(path, name):
    res = _api("GET", path, params={"search": name})
    for item in res.get("results", []):
        if item.get("name") == name:
            return item
    return None


def ensure_scope(name="groups"):
    """自定义 scope「groups」：claim 输出用户组名列表。"""
    existing = _find_by_name("/propertymappings/provider/scope/", name)
    payload = {
        "name": name,
        "scope_name": name,
        "description": "cube-studio/label-studio 集成：用户组名列表（平台角色映射与 LS 可见性共用）",
        "expression": GROUPS_SCOPE_EXPRESSION,
    }
    if existing:
        _api("PATCH", f"/propertymappings/provider/scope/{existing['pk']}/", payload)
        return existing["pk"]
    return _api("POST", "/propertymappings/provider/scope/", payload)["pk"]


def ensure_provider(name, redirect_uris, scopes, client_type="confidential", logout_redirect_uris=(),
                    invalidation_flow=DEFAULT_INVALIDATION_FLOW_SLUG):
    """OIDC Provider：存在则 PATCH 更新同值；client_secret 仅新建时生成。

    logout_redirect_uris 登记为 redirect_uri_type=logout 的条目——平台全量登出
    （RP-initiated logout）跳 end_session 时 post_logout_redirect_uri 的严格匹配白名单。
    返回 (pk, secret, client_id)——client_id 由 Authentik 自动生成（非 slug），
    每次执行后回读，保证接入端拿到真实值。
    """
    existing = _find_by_name("/providers/oauth2/", name)
    payload = {
        "name": name,
        "authorization_flow": _flow_pk(),
        "invalidation_flow": _flow_pk(invalidation_flow),
        "client_type": client_type,
        # 2026.x: grant_types 白名单，缺省不含 authorization_code——平台/LS 都是 code+PKCE 流
        "grant_types": ["authorization_code", "refresh_token"],
        "redirect_uris": [{"matching_mode": "strict", "url": u} for u in redirect_uris]  # 2026.x: dict 列表
        + [{"matching_mode": "strict", "url": u, "redirect_uri_type": "logout"}
           for u in logout_redirect_uris],
        "property_mappings": _scope_pks(scopes),
        "include_claims_in_id_token": True,
        "signing_key": _key_pk(),
        "access_code_validity": "hours=1",
    }
    if existing:
        _api("PATCH", f"/providers/oauth2/{existing['pk']}/", payload)
        pk, secret = existing["pk"], None  # 已有 secret，不覆盖
    else:
        secret = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(64))
        payload["client_secret"] = secret
        pk = _api("POST", "/providers/oauth2/", payload)["pk"]
    detail = _api("GET", f"/providers/oauth2/{pk}/")
    return pk, secret, detail["client_id"]


def ensure_application(name, slug, provider_pk):
    existing = _find_by_name("/core/applications/", name)
    payload = {
        "name": name,
        "slug": slug,
        "provider": provider_pk,
        "policy_engine_mode": "any",
    }
    if existing:
        _api("PATCH", f"/core/applications/{existing['slug']}/", payload)
    else:
        _api("POST", "/core/applications/", payload)


def ensure_scim_provider(name, url, token):
    """SCIM Provider（outbound）：LS SCIM 端点 + cube-* 组过滤；须绑 Application 才执行同步。

    2026.x 契约：property_mappings/property_mappings_group 引用 SCIM 映射对象
    （缺省则同步报 "No mappings configured" 停止）；group_filters 是组 uuid 列表
    （sync-scope：只推这些组；空列表=推全部组）。
    """
    existing = _find_by_name("/providers/scim/", name)
    user_mapping = ensure_scim_user_mapping()
    _, group_mapping = _default_scim_mappings()
    payload = {
        "name": name,
        "url": url,
        "token": token,
        "exclude_users_service_account": True,
        "property_mappings": [user_mapping],
        "property_mappings_group": [group_mapping] if group_mapping else [],
        "group_filters": _cube_group_pks(),
    }
    if existing:
        _api("PATCH", f"/providers/scim/{existing['pk']}/", payload)
        pk = existing["pk"]
    else:
        pk = _api("POST", "/providers/scim/", payload)["pk"]
    ensure_application(name, name, pk)
    return pk


def ensure_scim_user_mapping():
    """自定义 SCIM User 映射（userName=email），存在则更新 expression。"""
    name = "cube-studio SCIM Mapping: User"
    existing = _find_by_name("/propertymappings/provider/scim/", name)
    payload = {
        "name": name,
        "expression": CUSTOM_SCIM_USER_EXPRESSION,
    }
    if existing:
        _api("PATCH", f"/propertymappings/provider/scim/{existing['pk']}/", payload)
        return existing["pk"]
    return _api("POST", "/propertymappings/provider/scim/", payload)["pk"]


def _default_scim_mappings():
    """默认 SCIM User/Group 映射（新装自带）的 pk 对。"""
    user_pk = group_pk = None
    for m in _api("GET", "/propertymappings/provider/scim/").get("results", []):
        if m.get("name") == "authentik default SCIM Mapping: User":
            user_pk = m["pk"]
        elif m.get("name") == "authentik default SCIM Mapping: Group":
            group_pk = m["pk"]
    return user_pk, group_pk


def _cube_group_pks():
    """cube-* 组（平台项目组同步产物）的 uuid 列表——SCIM 组推送范围。"""
    pks = []
    for g in _api("GET", "/core/groups/", params={"ordering": "name"}).get("results", []):
        if g["name"].startswith("cube-"):
            pks.append(g["pk"])
    return pks


def _flow_pk(slug=DEFAULT_AUTH_FLOW_SLUG):
    res = _api("GET", "/flows/instances/", params={"slug": slug})
    for f in res.get("results", []):
        if f["slug"] == slug:
            return f["pk"]
    raise RuntimeError(f"未找到 flow: {slug}")


def _key_pk():
    res = _api("GET", "/crypto/certificatekeypairs/", params={"search": DEFAULT_KEY_NAME})
    for k in res.get("results", []):
        if k["name"] == DEFAULT_KEY_NAME:
            return k["pk"]
    raise RuntimeError(f"未找到签名 key: {DEFAULT_KEY_NAME}")


def _scope_pks(names):
    """标准 scope（openid/profile/email）按 scope_name 查，含自定义 groups。"""
    pks = []
    res = _api("GET", "/propertymappings/provider/scope/")
    for m in res.get("results", []):
        if m.get("scope_name") in names:
            pks.append(m["pk"])
    return pks


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cube-redirect", required=True, help="平台回调：/oauth-authorized/authentik 完整 URL")
    ap.add_argument("--cube-logout-redirect", default="",
                    help="平台登出后回跳地址（post_logout_redirect_uri，即平台 /login/ 完整 URL；"
                         "缺省由 --cube-redirect 推导）")
    ap.add_argument("--ls-redirect", required=True, help="LS 回调：/oidc/<org_pk>/callback/ 完整 URL（多个用逗号分隔）")
    ap.add_argument("--scim-url", default="", help="LS SCIM 端点（提供则创建 SCIM Provider）")
    ap.add_argument("--scim-token", default="", help="LS SCIM Bearer token（--scim-url 一起提供）")
    ap.add_argument("--print-secrets", action="store_true", help="输出 client_secret 明文（默认脱敏）")
    args = ap.parse_args()

    if not API_TOKEN:
        sys.exit("缺少 AUTHENTIK_API_TOKEN（可 source .env.local 或显式 export）")
    if bool(args.scim_url) != bool(args.scim_token):
        sys.exit("--scim-url 与 --scim-token 必须同时提供")

    cube_uris = [u.strip() for u in args.cube_redirect.split(",")]
    ls_uris = [u.strip() for u in args.ls_redirect.split(",")]
    cube_logout_uris = ([u.strip() for u in args.cube_logout_redirect.split(",")]
                        if args.cube_logout_redirect
                        else [derive_logout_redirect(u) for u in cube_uris])
    scope_pk = ensure_scope("groups")
    print(f"[scope] groups -> {scope_pk}")

    out = {}
    for name, uris, logout_uris, invalidation_flow in (
            ("cube-studio", cube_uris, cube_logout_uris, FULL_LOGOUT_INVALIDATION_FLOW_SLUG),
            ("label-studio", ls_uris, [], DEFAULT_INVALIDATION_FLOW_SLUG)):
        pk, secret, client_id = ensure_provider(name, uris, ["openid", "profile", "email", "groups"],
                                                logout_redirect_uris=logout_uris,
                                                invalidation_flow=invalidation_flow)
        ensure_application(name, name, pk)
        out[name] = {"provider_pk": pk, "client_id": client_id, "client_secret": secret}
        shown = secret if (secret and args.print_secrets) else "***"
        print(f"[provider] {name} -> {pk} (client_id: {client_id}, client_secret: {shown})")

    if args.scim_url:
        pk = ensure_scim_provider("cube-studio-scim", args.scim_url, args.scim_token)
        print(f"[scim] cube-studio-scim -> {pk} (url={args.scim_url}, filter=cube-*)")

    print("---")
    for name, v in out.items():
        secret = v["client_secret"] if args.print_secrets else "(见首次运行输出/自行在 UI 重设)"
        print(f"{name}: client_id={v['client_id']} slug={name} secret={secret}")
    print("接入端配置：platform AUTHENTIK_OIDC_CLIENT_ID="
          f"{out['cube-studio']['client_id']}；METADATA_URL="
          f"{BASE_URL}/application/o/cube-studio/.well-known/openid-configuration")


if __name__ == "__main__":
    main()
