# Label Studio IdP bootstrap（环境受限档：真实 Authentik 部署就绪后执行）。
# 幂等写入 LS 组织级 IdP 配置（OIDC discovery/client + SCIM token），重复执行=同值更新。
# 组→项目映射不在本脚本范围：组注册行由 Authentik SCIM 推送时创建（注册行即映射行），
# 标注项目级绑定由管理员在 LS 管理 UI 配置：
#   POST /api/iam/organizations/<pk>/idp/groups/  {"scim_group_display", "project"|"unit" 二选一}
# 已知 LS 侧缺口（2026-12-29 终审发现，属 LS 仓库任务）：LS ScimGroupsView 无 DELETE 端点，
# Authentik 删组时 SCIM DELETE 得 405，注册/映射行残留——平台删项目组后需在 LS 管理 UI
# 手工删除对应组映射行（GET /api/iam/organizations/<pk>/idp/groups/ 列表 + DELETE
# /api/iam/organizations/<pk>/idp/groups/<row_id>/），或待 LS 补 SCIM Groups DELETE。
import argparse
import os
import sys

import requests

TIMEOUT_SECONDS = 15


def _env(name):
    value = os.getenv(name, '')
    if not value:
        raise RuntimeError('缺少环境变量 %s' % name)
    return value


def build_payload(args, env):
    """IdP 配置 PUT payload（密钥只写；LS API 语义：留空=保持，故显式传）。"""
    payload = {
        'discovery_url': env['discovery_url'],
        'client_id': env['client_id'],
        'scopes': 'openid profile email groups',
        'use_pkce': True,
        'default_role': 'annotator',
        'jit_enabled': True,
    }
    if env.get('client_secret'):
        payload['client_secret'] = env['client_secret']
    if env.get('scim_token'):
        payload['scim_token'] = env['scim_token']
    return payload


def bootstrap(base_url, admin_token, org_pk, payload, dry_run=False):
    """探活 → PUT IdP 配置。LS 不可达/非 2xx 显式报错；dry_run 打印不落网。"""
    headers = {'Authorization': 'Token %s' % admin_token}
    if dry_run:
        redacted = dict(payload)
        for secret_key in ('client_secret', 'scim_token'):
            if secret_key in redacted:
                redacted[secret_key] = '***'
        print('[dry-run] GET %s/health' % base_url)
        print('[dry-run] PUT %s/api/iam/organizations/%s/idp/' % (base_url, org_pk))
        print('[dry-run] payload: %s' % redacted)
        return
    try:
        health = requests.get('%s/health' % base_url, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise RuntimeError('Label Studio 不可达: %s' % exc)
    if health.status_code != 200:
        raise RuntimeError('Label Studio 探活失败: HTTP %s' % health.status_code)
    try:
        resp = requests.put(
            '%s/api/iam/organizations/%s/idp/' % (base_url, org_pk),
            json=payload, headers=headers, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise RuntimeError('Label Studio 不可达（PUT idp）: %s' % exc)
    if resp.status_code >= 400:
        raise RuntimeError('IdP 配置写入失败: HTTP %s %s' % (resp.status_code, (resp.text or '')[:200]))
    return resp.json()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Label Studio 组织级 IdP 配置 bootstrap（幂等）')
    parser.add_argument('--dry-run', action='store_true', help='打印将执行的请求不落网')
    args = parser.parse_args(argv)
    try:
        base_url = _env('LABEL_STUDIO_URL').rstrip('/')
        admin_token = _env('LS_ADMIN_TOKEN')
        env = {
            'discovery_url': _env('AUTHENTIK_DISCOVERY_URL'),
            'client_id': _env('OIDC_CLIENT_ID'),
            'client_secret': os.getenv('OIDC_CLIENT_SECRET', ''),
            'scim_token': os.getenv('SCIM_TOKEN', ''),
        }
        org_pk = int(os.getenv('ORG_PK', '1'))
        payload = build_payload(args, env)
        result = bootstrap(base_url, admin_token, org_pk, payload, dry_run=args.dry_run)
        if result is not None:
            print('IdP 配置已写入: scim_enabled=%s' % result.get('scim_enabled'))
    except RuntimeError as exc:
        print('bootstrap 失败: %s' % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
