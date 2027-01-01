"""存储租赁（WP-B2）：workspace 惰性创建/唯一、PVC 与 hostpath 后端、扩容、释放、事件分段账单。"""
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
from myapp.models.model_rental_instance import RentalInstance
from myapp.models.model_storage_lease import StorageLease
from myapp.security import MyUser
from myapp.utils.rental import storage

USERNAME = 'storage-lease-test'
BASE_CONF = {
    'ENABLE_RENTAL': True,
    'RENTAL_NAMESPACE': 'rental',
    'RENTAL_WORKSPACE_FREE_GB': 20,
    'RENTAL_DATADISK_PRICE_PER_GB_HOUR': 0.5,
    'RENTAL_STORAGE_MAX': 100,
    'RENTAL_PRICES': {'V100': 16.0},
    'CLUSTERS': {
        'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/dev-kubeconfig', 'HOST': 'rental.example.com'},
    },
    'ENVIRONMENT': 'dev',
    'WORKSPACE_HOST_PATH': '/data/workspace',
}


def _cleanup_user():
    user = db.session.query(MyUser).filter_by(username=USERNAME).first()
    if user is None:
        return
    for bill in db.session.query(Bill).filter(Bill.user_id == user.id).all():
        db.session.delete(bill)
    for lease in db.session.query(StorageLease).filter(StorageLease.user_id == user.id).all():
        db.session.delete(lease)
    for inst in db.session.query(RentalInstance).filter(RentalInstance.created_by_fk == user.id).all():
        db.session.delete(inst)
    db.session.commit()
    db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
    db.session.query(MyUser).filter(MyUser.id == user.id).delete()
    db.session.commit()


def _make_user():
    user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                  first_name=USERNAME, last_name=USERNAME, balance='{}')
    db.session.add(user)
    db.session.commit()
    return user


def _mk_k8s(storage_class=None):
    k8s = mock.Mock()
    if storage_class:
        sc = SimpleNamespace(
            metadata=SimpleNamespace(name=storage_class,
                                     annotations={'storageclass.kubernetes.io/is-default-class': 'true'}))
        k8s.StorageV1Api.list_storage_class.return_value = SimpleNamespace(items=[sc])
    else:
        k8s.StorageV1Api.list_storage_class.return_value = SimpleNamespace(items=[])
    return k8s


class StorageLeaseTestBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with app.app_context():
            db.metadata.create_all(bind=db.engine, tables=[
                RentalInstance.__table__, StorageLease.__table__, Bill.__table__])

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


class WorkspaceCreateTest(StorageLeaseTestBase):

    def test_lazy_workspace_create_and_unique_per_user_cluster(self):
        k8s = _mk_k8s()
        lease = storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)
        self.assertTrue(lease.is_workspace)
        self.assertEqual(lease.size, 20)
        self.assertEqual(lease.mount_path, '/mnt/%s' % USERNAME)
        self.assertEqual(lease.pvc_name, 'storagelease-%s' % lease.id)
        self.assertEqual(lease.status, 'active')
        self.assertEqual(lease.user_id, self.user.id)
        again = storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)
        self.assertEqual(again.id, lease.id)
        k8s.v1.create_namespaced_persistent_volume_claim.assert_called_once()
        self.assertEqual(db.session.query(StorageLease).filter_by(
            user_id=self.user.id, cluster='dev', is_workspace=True).count(), 1)

    def test_workspace_with_default_storage_class_uses_real_pvc(self):
        k8s = _mk_k8s(storage_class='local-path')
        lease = storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)
        body = k8s.v1.create_namespaced_persistent_volume_claim.call_args.kwargs['body']
        self.assertEqual(body['spec']['storageClassName'], 'local-path')
        self.assertEqual(body['spec']['resources']['requests']['storage'], '20Gi')
        k8s.v1.create_persistent_volume.assert_not_called()
        self.assertEqual(lease.expand_dict['backend'], 'storageclass')

    def test_workspace_without_storage_class_uses_hostpath_nominal(self):
        k8s = _mk_k8s()
        lease = storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)
        k8s.v1.create_persistent_volume.assert_called_once()
        pv_body = k8s.v1.create_persistent_volume.call_args.kwargs['body']
        self.assertEqual(pv_body['spec']['hostPath']['path'],
                         '/data/workspace/storagelease/storagelease-%s' % lease.id)
        pvc_body = k8s.v1.create_namespaced_persistent_volume_claim.call_args.kwargs['body']
        self.assertEqual(pvc_body['spec']['volumeName'], 'storagelease-%s-pv' % lease.id)
        self.assertEqual(pvc_body['spec']['storageClassName'], '')
        self.assertEqual(lease.expand_dict['backend'], 'hostpath')

    def test_existing_pvc_409_is_idempotent(self):
        k8s = _mk_k8s(storage_class='local-path')
        k8s.v1.create_namespaced_persistent_volume_claim.side_effect = ApiException(status=409)
        lease = storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)
        self.assertEqual(lease.pvc_name, 'storagelease-%s' % lease.id)

    def test_pvc_create_error_propagates(self):
        k8s = _mk_k8s(storage_class='local-path')
        k8s.v1.create_namespaced_persistent_volume_claim.side_effect = ApiException(status=500)
        with self.assertRaises(ApiException):
            storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)

    def test_shared_disk_v1_rejected(self):
        with self.assertRaises(MyappException):
            storage.create_lease(db.session, self.user, 'shared', 'dev', 50,
                                 is_workspace=False, k8s_client=_mk_k8s())

    def test_size_limits_and_unique_workspace(self):
        k8s = _mk_k8s()
        with self.assertRaises(MyappException):
            storage.create_lease(db.session, self.user, 'ws', 'dev', 10, k8s_client=k8s)
        with self.assertRaises(MyappException):
            storage.create_lease(db.session, self.user, 'ws', 'dev', 101, k8s_client=k8s)
        with self.assertRaises(MyappException):
            storage.create_lease(db.session, self.user, 'ws', 'nope', 20, k8s_client=k8s)
        storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=k8s)
        with self.assertRaises(MyappException):
            storage.create_lease(db.session, self.user, 'ws2', 'dev', 20, k8s_client=k8s)

    def test_cluster_k8s_unreachable_raises(self):
        with mock.patch('myapp.utils.rental.K8s', side_effect=RuntimeError('apiserver down')):
            with self.assertRaises(RuntimeError):
                storage.ensure_workspace(db.session, self.user, 'dev')


class StorageBillingTest(StorageLeaseTestBase):

    T0 = datetime.datetime(2027, 1, 1, 0, 0, 0)

    def _make_workspace(self, k8s, size=None, t0=None):
        return storage.create_lease(db.session, self.user, 'ws', 'dev',
                                    size if size is not None else 20,
                                    k8s_client=k8s, now=t0 or self.T0)

    def test_free_quota_produces_no_bill(self):
        k8s = _mk_k8s(storage_class='local-path')
        lease = self._make_workspace(k8s, size=20)
        bill = storage.create_bill_segment(db.session, lease, self.T0 + datetime.timedelta(hours=10))
        self.assertIsNone(bill)
        storage.release_lease(db.session, lease, k8s_client=k8s,
                              now=self.T0 + datetime.timedelta(hours=10))
        self.assertEqual(db.session.query(Bill).filter(
            Bill.bill_id.like('storagelease_%s_%%' % lease.id)).count(), 0)

    def test_resize_settles_segment_and_creates_new_bill(self):
        k8s = _mk_k8s(storage_class='local-path')
        lease = self._make_workspace(k8s, size=20)
        # 20G → 30G：旧段在免费额度内不出账
        bill1 = storage.resize_lease(db.session, lease, 30, k8s_client=k8s,
                                     now=self.T0 + datetime.timedelta(hours=10))
        self.assertIsNone(bill1)
        self.assertEqual(lease.size, 30)
        # 30G 运行 10 小时后扩到 50G：应计 (30-20)*0.5*10 = 50 元
        bill2 = storage.resize_lease(db.session, lease, 50, k8s_client=k8s,
                                     now=self.T0 + datetime.timedelta(hours=20))
        self.assertIsNotNone(bill2)
        self.assertEqual(float(bill2.amount), 50.0)
        self.assertEqual(bill2.bill_id, 'storagelease_%s_20270101100000' % lease.id)
        self.assertEqual(bill2.expand_dict['bill_type'], 'storage_lease')
        self.assertEqual(bill2.status, 'unpaid')
        self.assertEqual(bill2.user_id, self.user.id)
        patch_body = k8s.v1.patch_namespaced_persistent_volume_claim.call_args.kwargs['body']
        self.assertEqual(patch_body['spec']['resources']['requests']['storage'], '50Gi')

    def test_resize_only_up_and_max_limit(self):
        k8s = _mk_k8s(storage_class='local-path')
        lease = self._make_workspace(k8s, size=20)
        with self.assertRaises(MyappException):
            storage.resize_lease(db.session, lease, 20, k8s_client=k8s, now=self.T0)
        with self.assertRaises(MyappException):
            storage.resize_lease(db.session, lease, 15, k8s_client=k8s, now=self.T0)
        with self.assertRaises(MyappException):
            storage.resize_lease(db.session, lease, 101, k8s_client=k8s, now=self.T0)

    def test_hostpath_resize_is_nominal_no_pvc_patch(self):
        k8s = _mk_k8s()
        lease = self._make_workspace(k8s, size=20)
        storage.resize_lease(db.session, lease, 40, k8s_client=k8s,
                             now=self.T0 + datetime.timedelta(hours=5))
        self.assertEqual(lease.size, 40)
        k8s.v1.patch_namespaced_persistent_volume_claim.assert_not_called()

    def test_bill_id_unique_per_segment_start(self):
        k8s = _mk_k8s(storage_class='local-path')
        lease = self._make_workspace(k8s, size=40)
        end = self.T0 + datetime.timedelta(hours=10)
        first = storage.create_bill_segment(db.session, lease, end)
        second = storage.create_bill_segment(db.session, lease, end)
        self.assertEqual(first.id, second.id)
        self.assertEqual(db.session.query(Bill).filter(
            Bill.bill_id.like('storagelease_%s_%%' % lease.id)).count(), 1)

    def test_release_settles_and_deletes_pvc_and_pv(self):
        k8s = _mk_k8s()
        lease = self._make_workspace(k8s, size=40)
        bill = storage.release_lease(db.session, lease, k8s_client=k8s,
                                     now=self.T0 + datetime.timedelta(hours=10))
        self.assertIsNotNone(bill)
        self.assertEqual(float(bill.amount), 100.0)  # (40-20)*0.5*10
        k8s.v1.delete_namespaced_persistent_volume_claim.assert_called_once_with(
            name=lease.pvc_name, namespace='rental')
        k8s.v1.delete_persistent_volume.assert_called_once_with(
            name='%s-pv' % lease.pvc_name)
        self.assertEqual(lease.status, 'released')
        self.assertIn('released_at', lease.expand_dict)
        with self.assertRaises(MyappException):
            storage.release_lease(db.session, lease, k8s_client=k8s, now=self.T0)

    def test_resize_rejected_after_release(self):
        k8s = _mk_k8s(storage_class='local-path')
        lease = self._make_workspace(k8s, size=40)
        storage.release_lease(db.session, lease, k8s_client=k8s,
                              now=self.T0 + datetime.timedelta(hours=1))
        with self.assertRaises(MyappException):
            storage.resize_lease(db.session, lease, 60, k8s_client=k8s,
                                 now=self.T0 + datetime.timedelta(hours=2))


if __name__ == '__main__':
    unittest.main()
