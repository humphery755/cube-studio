"""推理服务 sidecar/JWT（L63-11）与 Open-WebUI sidecar（DOC-25）纯函数单测。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/utils/test_inference_sidecar.py'
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from types import SimpleNamespace

from kubernetes.client.rest import ApiException

from myapp.utils import inference_sidecar as sidecar
from myapp.utils import inference_sidecar_jwk as jwk_util


def _service(**overrides):
    data = {
        'name': 'svc-model-v1',
        'namespace': 'service',
        'sidecar': '',
        'expand': '{}',
        'ports': '8000,8001',
    }
    data.update(overrides)
    return SimpleNamespace(**data)


class _FakeCustomObjectsApi:
    def __init__(self, existing=None):
        self.existing = set(existing or [])
        self.calls = []

    def get_namespaced_custom_object(self, **kwargs):
        key = (kwargs['plural'], kwargs['name'])
        self.calls.append(('get', kwargs))
        if key not in self.existing:
            raise ApiException(status=404, reason='Not Found')
        return {'metadata': {'name': kwargs['name']}}

    def create_namespaced_custom_object(self, **kwargs):
        self.calls.append(('create', kwargs))
        self.existing.add((kwargs['plural'], kwargs['body']['metadata']['name']))
        return kwargs['body']

    def replace_namespaced_custom_object(self, **kwargs):
        self.calls.append(('replace', kwargs))
        return kwargs['body']

    def delete_namespaced_custom_object(self, **kwargs):
        self.calls.append(('delete', kwargs))
        key = (kwargs['plural'], kwargs['name'])
        if key not in self.existing:
            raise ApiException(status=404, reason='Not Found')
        self.existing.discard(key)


def _fake_k8s(api):
    return SimpleNamespace(CustomObjectsApi=api)


class TestJwtJwk(unittest.TestCase):
    def test_jwk_structure_matches_doc(self):
        public_key, private_key = jwk_util.generate_rsa_jwk_pair('svc-a')
        self.assertEqual(public_key['kty'], 'RSA')
        self.assertEqual(public_key['alg'], 'RS256')
        self.assertEqual(public_key['kid'], 'svc-a')
        self.assertIn('n', public_key)
        self.assertIn('e', public_key)
        self.assertEqual(public_key['e'], 'AQAB')
        for field in ('d', 'p', 'q', 'dp', 'dq', 'qi', 'n', 'e', 'kid', 'kty', 'alg'):
            self.assertIn(field, private_key)
        self.assertEqual(private_key['n'], public_key['n'])

    def test_sign_and_verify_token(self):
        public_key, private_key = jwk_util.generate_rsa_jwk_pair('svc-sign')
        token = jwk_util.sign_jwt(private_key, {'iss': 'svc-sign', 'sub': 'alice'})
        claims = jwk_util.verify_jwt(public_key, token)
        self.assertEqual(claims['iss'], 'svc-sign')
        self.assertEqual(claims['sub'], 'alice')

    def test_jwcrypto_compatible(self):
        """官方文档客户端用 jwcrypto 加载本模块生成的 JWK 必须可用。"""
        try:
            from jwcrypto import jwk as jwcrypto_jwk
            from jwcrypto import jwt as jwcrypto_jwt
        except ImportError:
            self.skipTest('jwcrypto 未安装')
        public_key, private_key = jwk_util.generate_rsa_jwk_pair('svc-compat')
        key = jwcrypto_jwk.JWK.from_json(json.dumps(private_key))
        token = jwcrypto_jwt.JWT(header={'alg': 'RS256'}, claims={'iss': 'svc-compat'})
        token.make_signed_token(key)
        # jwcrypto 签的 token 用本模块公钥校验通过
        claims = jwk_util.verify_jwt(public_key, token.serialize())
        self.assertEqual(claims['iss'], 'svc-compat')


class TestSidecarOptions(unittest.TestCase):
    def test_normalize_adds_istio_for_jwt(self):
        service = _service(sidecar='jwt')
        parts = sidecar.normalize_sidecar(service)
        self.assertEqual(parts, ['jwt', 'istio'])
        self.assertEqual(service.sidecar, 'jwt,istio')

    def test_normalize_dedup_and_keeps_order(self):
        service = _service(sidecar='istio, jwt ,istio')
        self.assertEqual(sidecar.normalize_sidecar(service), ['istio', 'jwt'])
        self.assertEqual(service.sidecar, 'istio,jwt')

    def test_gateway_sidecar_rejected(self):
        for option in ('rate_limit', 'whitelist', 'quotalimit', 'security', 'search',
                       'retry', 'desensitization', 'prompt', 'value_map', 'value_fixed', 'monitor'):
            with self.assertRaises(ValueError):
                sidecar.validate_sidecar_options(_service(sidecar=option))

    def test_unknown_sidecar_rejected(self):
        with self.assertRaises(ValueError):
            sidecar.validate_sidecar_options(_service(sidecar='not_exist'))

    def test_supported_sidecar_accepted(self):
        self.assertEqual(sidecar.validate_sidecar_options(_service(sidecar='istio,jwt,open_webui')),
                         ['istio', 'jwt', 'open_webui'])


class TestJwtKeysState(unittest.TestCase):
    def test_ensure_keys_generates_and_is_idempotent(self):
        service = _service(sidecar='jwt,istio')
        expand = sidecar.ensure_jwt_keys(service)
        stored = json.loads(service.expand)
        self.assertEqual(stored['public_key']['kid'], service.name)
        self.assertEqual(stored['private_key']['kid'], service.name)
        self.assertEqual(expand['public_key'], stored['public_key'])
        first_n = stored['public_key']['n']
        sidecar.ensure_jwt_keys(service)
        self.assertEqual(json.loads(service.expand)['public_key']['n'], first_n)

    def test_ensure_keys_noop_without_jwt(self):
        service = _service(sidecar='istio', expand='{}')
        sidecar.ensure_jwt_keys(service)
        self.assertEqual(service.expand, '{}')

    def test_sync_jwt_state_drops_keys_when_jwt_removed(self):
        service = _service(sidecar='jwt')
        sidecar.sync_jwt_state(service)
        self.assertIn('public_key', json.loads(service.expand))
        service.sidecar = 'istio'
        sidecar.sync_jwt_state(service)
        stored = json.loads(service.expand)
        self.assertNotIn('public_key', stored)
        self.assertNotIn('private_key', stored)

    def test_invalid_expand_raises(self):
        service = _service(sidecar='jwt', expand='not-json')
        with self.assertRaises(ValueError):
            sidecar.ensure_jwt_keys(service)


class TestJwtIstioCrds(unittest.TestCase):
    def setUp(self):
        self.service = _service(sidecar='jwt')
        sidecar.sync_jwt_state(self.service)
        self.expand = json.loads(self.service.expand)

    def test_crds_structure(self):
        crds = sidecar.jwt_istio_crds(self.service)
        self.assertEqual(len(crds), 2)
        ra, ap = crds
        self.assertEqual(ra['apiVersion'], 'security.istio.io/v1beta1')
        self.assertEqual(ra['kind'], 'RequestAuthentication')
        self.assertEqual(ra['metadata'], {'name': 'svc-model-v1', 'namespace': 'service'})
        self.assertEqual(ra['spec']['selector'], {'matchLabels': {'app': 'svc-model-v1'}})
        rule = ra['spec']['jwtRules'][0]
        self.assertEqual(rule['issuer'], 'svc-model-v1')
        self.assertTrue(rule['forwardOriginalToken'])
        jwks = json.loads(rule['jwks'])
        self.assertEqual(jwks['keys'][0], self.expand['public_key'])
        self.assertEqual(ap['kind'], 'AuthorizationPolicy')
        self.assertEqual(ap['spec']['action'], 'DENY')
        self.assertEqual(ap['spec']['rules'][0]['from'][0]['source']['notRequestPrincipals'], ['*'])

    def test_no_jwt_returns_empty(self):
        service = _service(sidecar='istio', expand=self.service.expand)
        self.assertEqual(sidecar.jwt_istio_crds(service), [])

    def test_jwt_without_public_key_raises(self):
        service = _service(sidecar='jwt', expand='{}')
        with self.assertRaises(ValueError):
            sidecar.jwt_istio_crds(service)

    def test_custom_name_and_namespace(self):
        crds = sidecar.jwt_istio_crds(self.service, name='debug-svc', namespace='ns2')
        self.assertEqual(crds[0]['metadata'], {'name': 'debug-svc', 'namespace': 'ns2'})
        self.assertEqual(crds[0]['spec']['selector'], {'matchLabels': {'app': 'debug-svc'}})
        self.assertEqual(crds[0]['spec']['jwtRules'][0]['issuer'], 'svc-model-v1')


class TestApplyDeleteCrds(unittest.TestCase):
    def setUp(self):
        self.service = _service(sidecar='jwt')
        sidecar.sync_jwt_state(self.service)

    def test_apply_creates_when_missing_then_replaces(self):
        api = _FakeCustomObjectsApi(existing=[])
        k8s = _fake_k8s(api)
        applied = sidecar.apply_jwt_crds(k8s, self.service)
        self.assertEqual(len(applied), 2)
        self.assertEqual([c[0] for c in api.calls], ['get', 'create', 'get', 'create'])
        created_plurals = sorted(c[1]['plural'] for c in api.calls if c[0] == 'create')
        self.assertEqual(created_plurals, ['authorizationpolicies', 'requestauthentications'])
        # 第二次已存在 → replace
        api.calls.clear()
        sidecar.apply_jwt_crds(k8s, self.service)
        self.assertEqual([c[0] for c in api.calls], ['get', 'replace', 'get', 'replace'])

    def test_apply_other_error_raises(self):
        class ErrorApi(_FakeCustomObjectsApi):
            def get_namespaced_custom_object(self, **kwargs):
                raise ApiException(status=500, reason='boom')
        with self.assertRaises(ApiException):
            sidecar.apply_jwt_crds(_fake_k8s(ErrorApi()), self.service)

    def test_delete_ignores_404_and_raises_other(self):
        api = _FakeCustomObjectsApi(existing=[])
        deleted = sidecar.delete_jwt_crds(_fake_k8s(api), self.service)
        self.assertEqual(len(deleted), 2)
        api2 = _FakeCustomObjectsApi(existing=[('requestauthentications', 'svc-model-v1'),
                                               ('authorizationpolicies', 'svc-model-v1')])
        deleted2 = sidecar.delete_jwt_crds(_fake_k8s(api2), self.service)
        self.assertEqual(len(deleted2), 2)

        class ErrorApi(_FakeCustomObjectsApi):
            def delete_namespaced_custom_object(self, **kwargs):
                raise ApiException(status=503, reason='down')
        with self.assertRaises(ApiException):
            sidecar.delete_jwt_crds(_fake_k8s(ErrorApi()), self.service)

    def test_delete_by_name(self):
        api = _FakeCustomObjectsApi(existing=[('requestauthentications', 'debug-svc'),
                                               ('authorizationpolicies', 'debug-svc')])
        sidecar.delete_jwt_crds(_fake_k8s(api), name='debug-svc', namespace='service')
        deletes = [c[1] for c in api.calls if c[0] == 'delete']
        self.assertEqual(len(deletes), 2)
        self.assertTrue(all(d['name'] == 'debug-svc' and d['namespace'] == 'service' for d in deletes))

    def test_cleanup_three_names(self):
        names = []
        api = _FakeCustomObjectsApi()
        orig_delete = api.delete_namespaced_custom_object

        def record_delete(**kwargs):
            names.append((kwargs['name'], kwargs['plural']))
            return orig_delete(**kwargs)

        api.delete_namespaced_custom_object = record_delete
        sidecar.cleanup_jwt_crds_for_names(_fake_k8s(api), 'svc-a', 'service')
        self.assertEqual(len(names), 6)
        self.assertEqual({n for n, _ in names}, {'svc-a', 'debug-svc-a', 'test-svc-a'})


class TestOpenWebuiSidecar(unittest.TestCase):
    def test_open_webui_container_spec(self):
        service = _service(name='llm-v1', ports='8000', sidecar='open_webui')
        spec = sidecar.open_webui_sidecar(service)
        self.assertEqual(spec['name'], 'open-webui')
        self.assertEqual(spec['image'], 'ghcr.io/open-webui/open-webui:main')
        env = {item['name']: item['value'] for item in spec['env']}
        self.assertEqual(env['OPENAI_API_BASE_URL'], 'http://llm-v1.service.svc.cluster.local:8000/v1')
        self.assertEqual(env['OPENAI_API_BASE_URLS'], env['OPENAI_API_BASE_URL'])
        self.assertEqual(spec['ports'][0]['containerPort'], 8080)

    def test_sidecar_containers_only_open_webui(self):
        service = _service(sidecar='istio,jwt,open_webui')
        specs = sidecar.sidecar_container_specs(service)
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]['name'], 'open-webui')
        containers = sidecar.sidecar_v1_containers(service)
        self.assertEqual(len(containers), 1)
        self.assertEqual(containers[0].name, 'open-webui')
        self.assertEqual(containers[0].ports[0].container_port, 8080)
        env_names = [e.name for e in containers[0].env]
        self.assertIn('OPENAI_API_BASE_URL', env_names)

    def test_sidecar_containers_gateway_rejected(self):
        service = _service(sidecar='rate_limit')
        with self.assertRaises(ValueError):
            sidecar.sidecar_container_specs(service)


if __name__ == '__main__':
    unittest.main()
