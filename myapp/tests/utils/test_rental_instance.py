"""算力租赁实例生命周期（WP-B2）：创建/开机/关机/释放状态机、泛域名入口、SSH 信息。"""
import datetime
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from kubernetes.client.rest import ApiException

from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.models.model_pod import Pod
from myapp.models.model_rental_instance import RentalInstance
from myapp.models.model_storage_lease import StorageLease
from myapp.security import MyUser
from myapp.utils.rental import instance as rental_instance

USERNAME = 'rental-instance-test'
HOST = 'rental.example.com'
BASE_CONF = {
    'ENABLE_RENTAL': True,
    'RENTAL_NAMESPACE': 'rental',
    'RENTAL_WORKSPACE_FREE_GB': 20,
    'RENTAL_DATADISK_PRICE_PER_GB_HOUR': 0,
    'RENTAL_STORAGE_MAX': 10000,
    'RENTAL_PRICES': {'V100': 16.0, 'T4': 9.0},
    'CLUSTERS': {
        'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/dev-kubeconfig', 'HOST': HOST},
    },
    'ENVIRONMENT': 'dev',
}


def _cleanup_user():
    user = db.session.query(MyUser).filter_by(username=USERNAME).first()
    if user is None:
        return
    bills = db.session.query(Bill).filter(Bill.user_id == user.id).all()
    for bill in bills:
        db.session.delete(bill)
    for inst in db.session.query(RentalInstance).filter(RentalInstance.created_by_fk == user.id).all():
        db.session.delete(inst)
    for lease in db.session.query(StorageLease).filter(StorageLease.user_id == user.id).all():
        db.session.delete(lease)
    db.session.commit()
    db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
    db.session.query(MyUser).filter(MyUser.id == user.id).delete()
    db.session.commit()


def _make_user(balance=100.0):
    user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                  first_name=USERNAME, last_name=USERNAME,
                  balance=json.dumps({'balance': balance}))
    db.session.add(user)
    db.session.commit()
    return user


def _mk_k8s():
    k8s = mock.Mock()
    k8s.make_pod.return_value = (SimpleNamespace(metadata=SimpleNamespace(name='pod')), SimpleNamespace())
    k8s.CustomObjectsApi.create_namespaced_custom_object.return_value = {'kind': 'VirtualService'}
    # 集群未配置 StorageClass：workspace 走 hostpath 名义容量
    k8s.StorageV1Api.list_storage_class.return_value = SimpleNamespace(items=[])
    return k8s


def _create_payload(**overrides):
    payload = {
        'rental_type': 'single_gpu',
        'charge_mode': 'on_demand',
        'image_category': 'ide',
        'image_config': json.dumps({'image': 'registry/jupyter:v1', 'ports': [8080]}),
        'resource_cpu': '2',
        'resource_memory': '4G',
        'resource_gpu': '1(V100)',
    }
    payload.update(overrides)
    return payload


class RentalInstanceTestBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with app.app_context():
            db.metadata.create_all(bind=db.engine, tables=[
                RentalInstance.__table__, StorageLease.__table__, Bill.__table__, Pod.__table__])

    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        _cleanup_user()
        self.addCleanup(_cleanup_user)
        self.user = _make_user()
        patcher = mock.patch.dict(conf, BASE_CONF)
        patcher.start()
        self.addCleanup(patcher.stop)


class CreateInstanceTest(RentalInstanceTestBase):

    def test_create_sets_defaults_and_price(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        self.assertEqual(inst.status, 'created')
        self.assertEqual(inst.price_per_hour, 16.0)
        self.assertEqual(inst.namespace, 'rental')
        self.assertEqual(inst.cluster_name, 'dev')
        self.assertEqual(inst.ssh_user, 'root')
        self.assertTrue(inst.ssh_password)
        self.assertEqual(inst.ssh_port, 30000 + inst.id)
        self.assertEqual(inst.created_by_fk, self.user.id)

    def test_create_rejects_unknown_gpu_price(self):
        with self.assertRaises(MyappException):
            rental_instance.create_instance(db.session, self.user, _create_payload(resource_gpu='1(H100)'))

    def test_create_rejects_invalid_fields(self):
        for field, value in (('rental_type', 'bad'), ('charge_mode', 'bad'), ('image_category', 'bad')):
            with self.assertRaises(MyappException):
                rental_instance.create_instance(db.session, self.user, _create_payload(**{field: value}))

    def test_create_rejects_missing_image(self):
        with self.assertRaises(MyappException):
            rental_instance.create_instance(db.session, self.user, _create_payload(image_config='{}'))

    def test_disabled_rental_rejects(self):
        with mock.patch.dict(conf, {'ENABLE_RENTAL': False}):
            with self.assertRaises(MyappException):
                rental_instance.create_instance(db.session, self.user, _create_payload())
        saved = rental_instance.create_instance(db.session, self.user, _create_payload())
        with mock.patch.dict(conf, {'ENABLE_RENTAL': False}):
            with self.assertRaises(MyappException):
                rental_instance.start_instance(saved, user=self.user, k8s_client=_mk_k8s())


class LifecycleTest(RentalInstanceTestBase):

    def test_start_creates_pod_service_and_virtualservice(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        inst = rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        self.assertEqual(inst.status, 'running')
        self.assertTrue(inst.start_time)
        self.assertEqual(inst.pod_name, 'rental-%s' % inst.id)
        k8s.v1.create_namespaced_pod.assert_called_once()
        namespace_arg = k8s.v1.create_namespaced_pod.call_args.args[0]
        self.assertEqual(namespace_arg, 'rental')
        k8s.create_service.assert_called_once()
        k8s.CustomObjectsApi.create_namespaced_custom_object.assert_called_once()
        call_kwargs = k8s.CustomObjectsApi.create_namespaced_custom_object.call_args.kwargs
        body = call_kwargs['body']
        self.assertEqual(body['kind'], 'VirtualService')
        self.assertEqual(body['spec']['hosts'], [HOST])
        self.assertIn('/rental/%s/' % inst.pod_name, json.dumps(body))
        self.assertEqual(inst.host, HOST)
        self.assertIn('/rental/%s/' % inst.pod_name, inst.url)
        make_pod_kwargs = k8s.make_pod.call_args.kwargs
        self.assertEqual(make_pod_kwargs['image'], 'registry/jupyter:v1')
        self.assertEqual(make_pod_kwargs['resource_gpu'], '1(V100)')
        # 默认挂载惰性创建的 workspace PVC（storagelease-{id}）
        workspace = db.session.query(StorageLease).filter_by(user_id=self.user.id, is_workspace=True).one()
        self.assertEqual(workspace.pvc_name, 'storagelease-%s' % workspace.id)
        self.assertEqual(workspace.mount_path, '/mnt/%s' % USERNAME)
        self.assertEqual(make_pod_kwargs['volume_mount'],
                         'storagelease-%s(pvc-share):/mnt/%s' % (workspace.id, USERNAME))

    def test_start_uses_wildcard_host_for_ip(self):
        cluster_conf = dict(BASE_CONF['CLUSTERS'])
        cluster_conf['dev'] = {'NAME': 'dev', 'KUBECONFIG': '/tmp/dev-kubeconfig', 'HOST': '127.0.0.1'}
        with mock.patch.dict(conf, {'CLUSTERS': cluster_conf}):
            inst = rental_instance.create_instance(db.session, self.user, _create_payload())
            k8s = _mk_k8s()
            rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        body = k8s.CustomObjectsApi.create_namespaced_custom_object.call_args.kwargs['body']
        self.assertEqual(body['spec']['hosts'], ['*'])

    def test_start_virtualservice_409_is_idempotent(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        k8s.CustomObjectsApi.create_namespaced_custom_object.side_effect = ApiException(status=409)
        inst = rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        self.assertEqual(inst.status, 'running')

    def test_k8s_error_propagates(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        k8s.v1.create_namespaced_pod.side_effect = RuntimeError('apiserver down')
        with self.assertRaises(RuntimeError):
            rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)

    def test_stop_accumulates_usage_and_deletes_resources(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        t0 = datetime.datetime(2027, 1, 1, 0, 0, 0)
        inst = rental_instance.start_instance(inst, user=self.user, k8s_client=k8s, now=t0)
        inst = rental_instance.stop_instance(inst, k8s_client=k8s, now=t0 + datetime.timedelta(hours=2))
        self.assertEqual(inst.status, 'stopped')
        self.assertAlmostEqual(inst.expand_dict['used_seconds'], 7200.0, places=2)
        self.assertAlmostEqual(inst.duration_hours, 2.0, places=4)
        k8s.v1.delete_namespaced_pod.assert_called_once()
        k8s.v1.delete_namespaced_service.assert_called_once()
        k8s.CustomObjectsApi.delete_namespaced_custom_object.assert_called_once()

    def test_invalid_transitions_rejected(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        # created 不能直接关机 / 不能重复开机
        with self.assertRaises(MyappException):
            rental_instance.stop_instance(inst, k8s_client=k8s)
        rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        with self.assertRaises(MyappException):
            rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        rental_instance.release_instance(inst, k8s_client=k8s, settle=False)
        with self.assertRaises(MyappException):
            rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        with self.assertRaises(MyappException):
            rental_instance.release_instance(inst, k8s_client=k8s, settle=False)

    def test_release_running_instance_settles_billing(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        t0 = datetime.datetime(2027, 1, 1, 0, 0, 0)
        inst = rental_instance.start_instance(inst, user=self.user, k8s_client=k8s, now=t0)
        inst = rental_instance.release_instance(inst, k8s_client=k8s, now=t0 + datetime.timedelta(hours=1))
        self.assertEqual(inst.status, 'released')
        self.assertTrue(inst.release_time)
        # 1 小时 × 16 元/小时从余额扣减
        self.assertAlmostEqual(self.user.get_balance(), 84.0, places=2)

    def test_release_stopped_instance_without_pod_delete(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        k8s = _mk_k8s()
        inst = rental_instance.release_instance(inst, k8s_client=k8s, settle=False)
        self.assertEqual(inst.status, 'released')
        k8s.v1.delete_namespaced_pod.assert_not_called()

    def test_ssh_info_requires_running(self):
        inst = rental_instance.create_instance(db.session, self.user, _create_payload())
        with self.assertRaises(MyappException):
            rental_instance.get_ssh_info(inst)
        k8s = _mk_k8s()
        inst = rental_instance.start_instance(inst, user=self.user, k8s_client=k8s)
        info = rental_instance.get_ssh_info(inst)
        self.assertEqual(info['ssh_user'], 'root')
        self.assertEqual(info['ssh_host'], HOST)
        self.assertEqual(info['ssh_port'], 30000 + inst.id)
        self.assertIn('ssh -p %s root@%s' % (inst.ssh_port, HOST), info['command'])

    def test_cluster_not_exist_rejected(self):
        with mock.patch.dict(conf, {'CLUSTERS': {}}):
            with self.assertRaises(MyappException):
                rental_instance.create_instance(db.session, self.user, _create_payload())


if __name__ == '__main__':
    unittest.main()
