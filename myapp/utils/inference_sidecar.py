"""推理服务 sidecar 装配与 JWT 认证（L63-11 / DOC-25）。

选型说明：
- RSA 密钥与 JWK 结构用 cryptography（Apache-2.0/BSD）生成，输出与官方文档 `jwcrypto.jwk.JWK.generate`
  完全兼容的 RS256 JWK（kid=服务英文名）；PyJWT（MIT）负责签发校验辅助。不引入 jwcrypto（LGPL-3.0）
  作为运行时必选依赖，客户/测试如需用官方文档的 jwcrypto 用法可直接加载本模块生成的 JWK。
- 鉴权校验交给 Istio 官方 CRD `security.istio.io/v1beta1` 的 RequestAuthentication + AuthorizationPolicy，
  不自造鉴权网关；删除/下发走 CustomObjectsApi（幂等 create-or-replace，404 视为不存在）。
- 网关插件类 sidecar（限速/黑白名单/额度/内容安全/提示词模板/参数映射/脱敏/重试/联网等）按用户裁决
  「大模型网关不实现」不做；本模块只装配非网关类 sidecar（istio/jwt 无伴随容器，open_webui 为官方镜像）。
"""
import base64
import json
import re

from flask_babel import gettext as __

from myapp import conf
from myapp.utils.inference_sidecar_jwk import generate_rsa_jwk_pair

JWT_GROUP = 'security.istio.io'
JWT_VERSION = 'v1beta1'
CRD_PLURALS = {
    'RequestAuthentication': 'requestauthentications',
    'AuthorizationPolicy': 'authorizationpolicies',
}

# 平台支持的伴随 sidecar：istio/jwt 由网格与 CRD 实现，不额外起容器；open_webui 为伴随容器
SUPPORTED_SIDECARS = {'istio', 'jwt', 'open_webui'}
# 网关插件类 sidecar：用户裁决不实现，保存/装配时显式拒绝，避免静默无效
GATEWAY_SIDECARS = {
    'rate_limit', 'monitor', 'whitelist', 'quotalimit', 'security', 'search',
    'retry', 'desensitization', 'prompt', 'value_map', 'value_fixed',
}

DEFAULT_OPEN_WEBUI_IMAGE = 'ghcr.io/open-webui/open-webui:main'
OPEN_WEBUI_PORT = 8080


def parse_sidecar(value):
    """sidecar 字段（csv/空白分隔）→ 去重有序列表。"""
    if not value:
        return []
    if isinstance(value, (list, tuple)):
        raw_parts = [str(x) for x in value]
    else:
        raw_parts = re.split(r'[,;\s]+', str(value))
    parts = []
    for part in raw_parts:
        part = part.strip()
        if part and part not in parts:
            parts.append(part)
    return parts


def validate_sidecar_options(service_or_value):
    """校验 sidecar 选项：未支持的（网关插件）显式抛错，不静默忽略。"""
    value = getattr(service_or_value, 'sidecar', service_or_value)
    parts = parse_sidecar(value)
    unknown = [p for p in parts if p not in SUPPORTED_SIDECARS]
    if unknown:
        gateway = [p for p in unknown if p in GATEWAY_SIDECARS]
        if gateway:
            raise ValueError(__('sidecar 网关插件类能力（%s）未实现（大模型网关不实现裁决），请移除后再保存')
                             % ','.join(gateway))
        raise ValueError(__('不支持的 sidecar 选项：%s') % ','.join(unknown))
    return parts


def normalize_sidecar(service):
    """规范化 sidecar：jwt 依赖 istio，自动补齐 istio；返回规范化后的选项列表。"""
    parts = parse_sidecar(getattr(service, 'sidecar', ''))
    if 'jwt' in parts and 'istio' not in parts:
        parts.append('istio')
    service.sidecar = ','.join(parts)
    return parts


def _load_expand(service):
    raw = getattr(service, 'expand', '') or '{}'
    if not isinstance(raw, dict):
        try:
            expand = json.loads(raw)
        except (TypeError, ValueError) as e:
            raise ValueError(__('服务 %s 的 expand 不是合法 JSON：%s') % (getattr(service, 'name', ''), e))
    else:
        expand = dict(raw)
    if not isinstance(expand, dict):
        raise ValueError(__('服务 %s 的 expand 必须是 JSON 对象') % getattr(service, 'name', ''))
    return expand


def _save_expand(service, expand):
    service.expand = json.dumps(expand, indent=4, ensure_ascii=False)


def ensure_jwt_keys(service):
    """sidecar 含 jwt 且 expand 无密钥时生成 RSA2048 RS256 密钥对（kid=服务英文名）并写回 expand。"""
    parts = parse_sidecar(getattr(service, 'sidecar', ''))
    expand = _load_expand(service)
    if 'jwt' not in parts:
        return expand
    if not expand.get('public_key') or not expand.get('private_key'):
        public_key, private_key = generate_rsa_jwk_pair(service.name)
        expand['public_key'] = public_key
        expand['private_key'] = private_key
        _save_expand(service, expand)
    return expand


def drop_jwt_keys(service):
    """取消 jwt 时删除 expand 里的公私钥（无密钥时不改动原 expand 文本）。"""
    expand = _load_expand(service)
    removed = False
    for key in ('public_key', 'private_key'):
        if key in expand:
            expand.pop(key)
            removed = True
    if removed:
        _save_expand(service, expand)
    return expand


def sync_jwt_state(service):
    """保存服务前统一处理 sidecar：校验选项 + jwt 自动补 istio + 生成/清理密钥。"""
    validate_sidecar_options(service)
    parts = normalize_sidecar(service)
    if 'jwt' in parts:
        ensure_jwt_keys(service)
    else:
        drop_jwt_keys(service)
    return parts


def _service_namespace(service, namespace=None):
    if namespace:
        return namespace
    ns = getattr(service, 'namespace', '') or ''
    if not ns:
        project = getattr(service, 'project', None)
        ns = getattr(project, 'service_namespace', '') if project else ''
    if not ns:
        raise ValueError(__('服务 %s 缺少命名空间，无法下发/清理 JWT CRD') % getattr(service, 'name', ''))
    return ns


def jwt_istio_crds(service, name=None, namespace=None):
    """生成 Istio RequestAuthentication + AuthorizationPolicy（仅 jwt 开启时返回两个 dict）。"""
    parts = parse_sidecar(getattr(service, 'sidecar', ''))
    if 'jwt' not in parts:
        return []
    expand = _load_expand(service)
    public_key = expand.get('public_key')
    if not public_key:
        raise ValueError(__('服务 %s 开启 jwt 但 expand 缺少 public_key，请重新保存服务生成密钥') % service.name)
    crd_name = name or service.name
    ns = _service_namespace(service, namespace)
    jwks = json.dumps({'keys': [public_key]}, separators=(',', ':'), ensure_ascii=False)
    selector = {'matchLabels': {'app': crd_name}}
    metadata = {'name': crd_name, 'namespace': ns}
    request_auth = {
        'apiVersion': '%s/%s' % (JWT_GROUP, JWT_VERSION),
        'kind': 'RequestAuthentication',
        'metadata': dict(metadata),
        'spec': {
            'selector': selector,
            'jwtRules': [{
                'issuer': service.name,
                'jwks': jwks,
                'forwardOriginalToken': True,
            }],
        },
    }
    auth_policy = {
        'apiVersion': '%s/%s' % (JWT_GROUP, JWT_VERSION),
        'kind': 'AuthorizationPolicy',
        'metadata': dict(metadata),
        'spec': {
            'selector': selector,
            'action': 'DENY',
            'rules': [{
                'from': [{'source': {'notRequestPrincipals': ['*']}}],
            }],
        },
    }
    return [request_auth, auth_policy]


def _api_exception():
    from kubernetes.client.rest import ApiException
    return ApiException


def apply_jwt_crds(k8s_client, service, name=None, namespace=None):
    """创建/更新 JWT 两个 Istio CRD（幂等 create-or-replace）。返回应用到的 CRD 名称。"""
    crds = jwt_istio_crds(service, name=name, namespace=namespace)
    applied = []
    api = k8s_client.CustomObjectsApi
    ApiException = _api_exception()
    for body in crds:
        plural = CRD_PLURALS[body['kind']]
        ns = body['metadata']['namespace']
        obj_name = body['metadata']['name']
        try:
            api.get_namespaced_custom_object(group=JWT_GROUP, version=JWT_VERSION,
                                             namespace=ns, plural=plural, name=obj_name)
            api.replace_namespaced_custom_object(group=JWT_GROUP, version=JWT_VERSION,
                                                 namespace=ns, plural=plural, name=obj_name, body=body)
        except ApiException as e:
            if e.status != 404:
                raise
            api.create_namespaced_custom_object(group=JWT_GROUP, version=JWT_VERSION,
                                                namespace=ns, plural=plural, body=body)
        applied.append({'kind': body['kind'], 'name': obj_name, 'namespace': ns})
    return applied


def _resolve_target(service, name=None, namespace=None):
    if isinstance(service, str):
        obj_name = name or service
        ns = namespace or ''
    else:
        obj_name = name or getattr(service, 'name', '')
        ns = _service_namespace(service, namespace)
    if not obj_name:
        raise ValueError(__('删除 JWT CRD 缺少服务名'))
    if not ns:
        raise ValueError(__('删除 JWT CRD 缺少命名空间'))
    return obj_name, ns


def delete_jwt_crds(k8s_client, service=None, name=None, namespace=None):
    """删除服务对应的 JWT CRD；404 视为不存在，其余错误上抛。"""
    obj_name, ns = _resolve_target(service, name=name, namespace=namespace)
    api = k8s_client.CustomObjectsApi
    ApiException = _api_exception()
    deleted = []
    for kind, plural in CRD_PLURALS.items():
        try:
            api.delete_namespaced_custom_object(group=JWT_GROUP, version=JWT_VERSION,
                                                namespace=ns, plural=plural, name=obj_name)
        except ApiException as e:
            if e.status != 404:
                raise
        deleted.append({'kind': kind, 'name': obj_name, 'namespace': ns})
    return deleted


def cleanup_jwt_crds_for_names(k8s_client, service_name, namespace):
    """对齐 delete_old_service 的三份服务名（prod/debug/test）清理 JWT CRD。"""
    deleted = []
    for name in [service_name, 'debug-' + service_name, 'test-' + service_name]:
        deleted.extend(delete_jwt_crds(k8s_client, name=name, namespace=namespace))
    return deleted


def open_webui_sidecar(service, port=None, image=None):
    """Open-WebUI（DOC-25）伴随容器规格：官方镜像 + 指向推理服务的 OpenAI 兼容地址。"""
    ns = _service_namespace(service)
    if port is None:
        ports = getattr(service, 'ports', '80') or '80'
        first_port = ports.replace('，', ',').split(',')[0].strip()
        port = int(first_port)
    base_url = 'http://%s.%s.svc.cluster.local:%s/v1' % (service.name, ns, port)
    return {
        'name': 'open-webui',
        'image': image or conf.get('OPEN_WEBUI_IMAGE', DEFAULT_OPEN_WEBUI_IMAGE),
        'imagePullPolicy': conf.get('IMAGE_PULL_POLICY', 'Always'),
        'ports': [{'name': 'http', 'containerPort': OPEN_WEBUI_PORT, 'protocol': 'TCP'}],
        'env': [
            {'name': 'OPENAI_API_BASE_URL', 'value': base_url},
            {'name': 'OPENAI_API_BASE_URLS', 'value': base_url},
            {'name': 'OPENAI_API_KEY', 'value': conf.get('OPEN_WEBUI_OPENAI_API_KEY', 'sk-cube-studio')},
            {'name': 'ENABLE_OLLAMA_API', 'value': 'false'},
        ],
        'readinessProbe': {
            'httpGet': {'path': '/health', 'port': OPEN_WEBUI_PORT},
            'initialDelaySeconds': 30,
            'periodSeconds': 60,
            'timeoutSeconds': 5,
        },
    }


def sidecar_container_specs(service, port=None):
    """按 sidecar 选项生成伴随容器规格（字典形式）。"""
    parts = validate_sidecar_options(service)
    specs = []
    if 'open_webui' in parts:
        specs.append(open_webui_sidecar(service, port=port))
    return specs


def sidecar_v1_containers(service, port=None):
    """伴随容器 → kubernetes V1Container 列表（create_deployment(sidecar=...) 直接可用）。"""
    from kubernetes import client
    containers = []
    for spec in sidecar_container_specs(service, port=port):
        env = [client.V1EnvVar(name=item['name'], value=item['value']) for item in spec.get('env', [])]
        ports = [client.V1ContainerPort(name=item.get('name'), container_port=item['containerPort'],
                                        protocol=item.get('protocol', 'TCP'))
                 for item in spec.get('ports', [])]
        probe = None
        if spec.get('readinessProbe'):
            raw_probe = spec['readinessProbe']
            http_get = raw_probe.get('httpGet', {})
            probe = client.V1Probe(
                http_get=client.V1HTTPGetAction(path=http_get.get('path'), port=http_get.get('port')),
                initial_delay_seconds=raw_probe.get('initialDelaySeconds'),
                period_seconds=raw_probe.get('periodSeconds'),
                timeout_seconds=raw_probe.get('timeoutSeconds'),
            )
        containers.append(client.V1Container(
            name=spec['name'],
            image=spec['image'],
            image_pull_policy=spec.get('imagePullPolicy'),
            ports=ports,
            env=env,
            readiness_probe=probe,
        ))
    return containers
