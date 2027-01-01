"""存储盘类型扩展（L38-2）：CSI StorageClass PVC 声明（cfs/oss/cos/nas/glusterfs/cephfs/s3）。"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from kubernetes.client.rest import ApiException

from myapp import conf
from myapp.utils import storage_provisioner


def _storage(storage_type='cephfs', name='team-data', capacity='100Gi', expand='{"storage_class": "ceph-rbd"}'):
    return SimpleNamespace(name=name, type=storage_type, capacity=capacity, expand=expand)


class TestPvcSpec(unittest.TestCase):

    def test_spec_from_expand(self):
        spec = storage_provisioner.pvc_spec(_storage(expand='{"storage_class": "ceph-rbd", "access_mode": "ReadWriteOnce", "namespace": "jupyter"}'))
        self.assertEqual(spec['name'], 'team-data')
        self.assertEqual(spec['storage_class'], 'ceph-rbd')
        self.assertEqual(spec['access_mode'], 'ReadWriteOnce')
        self.assertEqual(spec['namespace'], 'jupyter')
        self.assertEqual(spec['capacity'], '100Gi')

    def test_defaults(self):
        with mock.patch.dict(conf, {'STORAGE_NAMESPACE': 'pipeline'}):
            spec = storage_provisioner.pvc_spec(_storage())
        self.assertEqual(spec['access_mode'], 'ReadWriteMany')
        self.assertEqual(spec['namespace'], 'pipeline')

    def test_missing_storage_class_raises(self):
        with self.assertRaises(ValueError) as ctx:
            storage_provisioner.pvc_spec(_storage(expand='{}'))
        self.assertIn('storage_class', str(ctx.exception))

    def test_missing_capacity_raises(self):
        with self.assertRaises(ValueError) as ctx:
            storage_provisioner.pvc_spec(_storage(capacity=''))
        self.assertIn('capacity', str(ctx.exception))


class TestEnsurePvc(unittest.TestCase):

    def test_build_pvc_object_fields(self):
        pvc = storage_provisioner.build_pvc_object(
            _storage(expand='{"storage_class": "cos-csi", "annotations": {"a": "b"}, "namespace": "pipeline"}'))
        self.assertEqual(pvc.metadata.name, 'team-data')
        self.assertEqual(pvc.metadata.namespace, 'pipeline')
        self.assertEqual(pvc.metadata.annotations, {'a': 'b'})
        self.assertEqual(pvc.spec.storage_class_name, 'cos-csi')
        self.assertEqual(pvc.spec.access_modes, ['ReadWriteMany'])
        self.assertEqual(pvc.spec.resources.requests['storage'], '100Gi')

    def test_ensure_pvc_creates_when_missing(self):
        k8s = mock.Mock()
        k8s.v1.read_namespaced_persistent_volume_claim.side_effect = ApiException(status=404)
        storage_provisioner.ensure_pvc(_storage(), k8s_client=k8s)
        k8s.v1.create_namespaced_persistent_volume_claim.assert_called_once()

    def test_ensure_pvc_returns_existing(self):
        k8s = mock.Mock()
        existing = object()
        k8s.v1.read_namespaced_persistent_volume_claim.return_value = existing
        self.assertIs(storage_provisioner.ensure_pvc(_storage(), k8s_client=k8s), existing)
        k8s.v1.create_namespaced_persistent_volume_claim.assert_not_called()

    def test_ensure_pvc_propagates_other_errors(self):
        k8s = mock.Mock()
        k8s.v1.read_namespaced_persistent_volume_claim.side_effect = ApiException(status=500)
        with self.assertRaises(ApiException):
            storage_provisioner.ensure_pvc(_storage(), k8s_client=k8s)


if __name__ == '__main__':
    unittest.main()
