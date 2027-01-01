"""算力租赁 / 存储租赁视图（WP-B2）：开关拒绝、本人可见性、生命周期 action、SSH、市场、扩容/释放端点。"""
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

from flask import g

from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.models.model_pod import Pod
from myapp.models.model_rental_instance import RentalInstance
from myapp.models.model_storage_lease import StorageLease
from myapp.security import MyUser
from myapp.utils.rental import instance as rental_instance
from myapp.utils.rental import storage
from myapp.views.view_rental import Rental_ModelView, RentalOwnerFilter
from myapp.views.view_storage_lease import StorageLease_ModelView, StorageLeaseOwnerFilter

USERNAME = 'rental-view-test'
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
    for inst in db.session.query(RentalInstance).filter(RentalInstance.created_by_fk == user.id).all():
        db.session.delete(inst)
    for lease in db.session.query(StorageLease).filter(StorageLease.user_id == user.id).all():
        db.session.delete(lease)
    db.session.commit()
    db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': user.id})
    db.session.query(MyUser).filter(MyUser.id == user.id).delete()
    db.session.commit()


def _make_user():
    user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                  first_name=USERNAME, last_name=USERNAME,
                  balance=json.dumps({'balance': 1000.0}))
    db.session.add(user)
    db.session.commit()
    return user


def _mk_k8s():
    k8s = mock.Mock()
    k8s.make_pod.return_value = (SimpleNamespace(), SimpleNamespace())
    k8s.CustomObjectsApi.create_namespaced_custom_object.return_value = {}
    k8s.StorageV1Api.list_storage_class.return_value = SimpleNamespace(items=[])
    return k8s


def _body(resp):
    if isinstance(resp, dict):
        return resp
    return json.loads(resp.get_data(as_text=True))


def _status(resp):
    return resp.status_code if hasattr(resp, 'status_code') else 200


class RentalViewTestBase(unittest.TestCase):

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

    def _req_ctx(self, user=None, json_data=None):
        if json_data is None:
            return app.test_request_context('/rental')
        return app.test_request_context('/rental', json=json_data)

    def _create_instance(self, **overrides):
        data = {
            'rental_type': 'single_gpu', 'charge_mode': 'on_demand',
            'image_category': 'ide',
            'image_config': json.dumps({'image': 'registry/jupyter:v1', 'ports': [8080]}),
            'resource_cpu': '2', 'resource_memory': '4G', 'resource_gpu': '1(V100)',
        }
        data.update(overrides)
        return rental_instance.create_instance(db.session, self.user, data)


class RentalVisibilityAndGateTest(RentalViewTestBase):

    def test_owner_filter_non_admin_scoped_to_self(self):
        owner_filter = RentalOwnerFilter('id', SimpleNamespace(obj=RentalInstance))
        with app.test_request_context('/rental'):
            g.user = self.user
            query = owner_filter.apply(db.session.query(RentalInstance), lambda: None)
            self.assertIn('created_by_fk =', str(query))
        admin = mock.Mock()
        admin.is_admin.return_value = True
        with app.test_request_context('/rental'):
            g.user = admin
            query = owner_filter.apply(db.session.query(RentalInstance), lambda: None)
            self.assertNotIn('WHERE', str(query).upper())

    def test_disabled_rental_rejects_list_and_endpoints(self):
        inst = self._create_instance()
        with mock.patch.dict(conf, {'ENABLE_RENTAL': False}):
            with self._req_ctx(user=self.user):
                g.user = self.user
                view = Rental_ModelView()
                resp = view.get_list()
                self.assertEqual(_status(resp), 403)
                self.assertIn('ENABLE_RENTAL', _body(resp)['message'])
                resp = view.market()
                self.assertEqual(_status(resp), 403)
                resp = view.start(inst.id)
                self.assertEqual(_status(resp), 403)
                with self.assertRaises(MyappException):
                    view.pre_add(RentalInstance(rental_type='single_gpu', charge_mode='on_demand',
                                                image_category='ide'))

    def test_lifecycle_actions_and_ssh(self):
        inst = self._create_instance()
        view = Rental_ModelView()
        k8s = _mk_k8s()
        with self._req_ctx(user=self.user), \
             mock.patch('myapp.utils.rental.instance.cluster_k8s', return_value=k8s):
            g.user = self.user
            resp = view.start(inst.id)
            self.assertEqual(_status(resp), 200)
            body = _body(resp)
            self.assertEqual(body['status'], 0)
            self.assertEqual(body['result']['status'], 'running')
            ssh_resp = view.ssh(inst.id)
            ssh_body = _body(ssh_resp)
            self.assertEqual(ssh_body['status'], 0)
            self.assertEqual(ssh_body['result']['ssh_user'], 'root')
            self.assertTrue(ssh_body['result']['ssh_password'])
            self.assertIn('ssh -p', ssh_body['result']['command'])
            resp = view.stop(inst.id)
            self.assertEqual(_body(resp)['result']['status'], 'stopped')
            resp = view.release(inst.id)
            self.assertEqual(_body(resp)['result']['status'], 'released')

    def test_non_owner_rejected(self):
        other = MyUser(username='%s-other' % USERNAME, email='other@example.com', active=True,
                       first_name='o', last_name='o')
        db.session.add(other)
        db.session.commit()
        self.addCleanup(self._cleanup_other, other.id)
        data = {
            'rental_type': 'single_gpu', 'charge_mode': 'on_demand', 'image_category': 'ide',
            'image_config': json.dumps({'image': 'img'}),
            'resource_cpu': '1', 'resource_memory': '1G', 'resource_gpu': '1(V100)',
        }
        inst = rental_instance.create_instance(db.session, other, data)
        view = Rental_ModelView()
        with self._req_ctx(user=self.user), \
             mock.patch('myapp.utils.rental.instance.cluster_k8s', return_value=_mk_k8s()):
            g.user = self.user
            resp = view.start(inst.id)
            self.assertEqual(_status(resp), 400)
            self.assertIn('无权操作他人', _body(resp)['message'])
        admin = mock.Mock()
        admin.is_admin.return_value = True
        with self._req_ctx(), \
             mock.patch('myapp.utils.rental.instance.cluster_k8s', return_value=_mk_k8s()):
            g.user = admin
            resp = view.ssh(inst.id)
            # admin 可通过归属校验，但实例未运行 → 业务拒绝而非无权
            self.assertEqual(_status(resp), 400)
            self.assertIn('未运行', _body(resp)['message'])

    def _cleanup_other(self, uid):
        db.session.rollback()
        for inst in db.session.query(RentalInstance).filter(RentalInstance.created_by_fk == uid).all():
            db.session.delete(inst)
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': uid})
        db.session.query(MyUser).filter(MyUser.id == uid).delete()
        db.session.commit()

    def test_market_endpoint(self):
        view = Rental_ModelView()
        sample = {'prices': {'V100': 16.0}, 'clusters': [{'name': 'dev', 'nodes': []}]}
        with self._req_ctx(user=self.user), \
             mock.patch('myapp.views.view_rental.rental_market.market_overview', return_value=sample):
            g.user = self.user
            body = _body(view.market())
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['result'], sample)

    def test_pre_add_sets_defaults(self):
        view = Rental_ModelView()
        item = RentalInstance(rental_type='single_gpu', charge_mode='on_demand', image_category='ide',
                              image_config=json.dumps({'image': 'img'}),
                              resource_cpu='2', resource_memory='4G', resource_gpu='1(V100)')
        with self._req_ctx(user=self.user):
            g.user = self.user
            view.pre_add(item)
        self.assertEqual(item.price_per_hour, 16.0)
        self.assertEqual(item.status, 'created')
        self.assertEqual(item.created_by_fk, self.user.id)
        self.assertEqual(item.namespace, 'rental')


class StorageLeaseViewTest(RentalViewTestBase):

    def test_owner_filter_non_admin_scoped_to_user(self):
        owner_filter = StorageLeaseOwnerFilter('id', SimpleNamespace(obj=StorageLease))
        with app.test_request_context('/lease'):
            g.user = self.user
            query = owner_filter.apply(db.session.query(StorageLease), lambda: None)
            self.assertIn('user_id =', str(query))
        admin = mock.Mock()
        admin.is_admin.return_value = True
        with app.test_request_context('/lease'):
            g.user = admin
            query = owner_filter.apply(db.session.query(StorageLease), lambda: None)
            self.assertNotIn('WHERE', str(query).upper())

    def test_disabled_rental_rejects(self):
        lease = storage.ensure_workspace(db.session, self.user, 'dev', k8s_client=_mk_k8s())
        with mock.patch.dict(conf, {'ENABLE_RENTAL': False}):
            with self._req_ctx(user=self.user, json_data={'size': 30}):
                g.user = self.user
                view = StorageLease_ModelView()
                resp = view.get_list()
                self.assertEqual(_status(resp), 403)
                resp = view.resize(lease.id)
                self.assertEqual(_status(resp), 403)
                resp = view.release(lease.id)
                self.assertEqual(_status(resp), 403)
                with self.assertRaises(MyappException):
                    view.pre_add(StorageLease(name='ws', cluster='dev', is_workspace=True, size=20))

    def test_workspace_endpoint_lazy_creates(self):
        view = StorageLease_ModelView()
        k8s = _mk_k8s()
        with self._req_ctx(user=self.user, json_data={'cluster': 'dev'}), \
             mock.patch('myapp.utils.rental.storage.cluster_k8s', return_value=k8s):
            g.user = self.user
            body = _body(view.workspace())
        self.assertEqual(body['status'], 0)
        self.assertEqual(body['result']['size'], 20.0)
        self.assertEqual(body['result']['pvc_name'], 'storagelease-%s' % body['result']['id'])
        again = StorageLease_ModelView()
        with self._req_ctx(user=self.user, json_data={'cluster': 'dev'}), \
             mock.patch('myapp.utils.rental.storage.cluster_k8s', return_value=k8s):
            g.user = self.user
            body2 = _body(again.workspace())
        self.assertEqual(body2['result']['id'], body['result']['id'])

    def test_resize_and_release_endpoints(self):
        k8s = _mk_k8s()
        with mock.patch('myapp.utils.rental.storage.cluster_k8s', return_value=k8s):
            lease = storage.create_lease(db.session, self.user, 'ws', 'dev', 20,
                                         k8s_client=k8s, now=datetime.datetime(2027, 1, 1))
            view = StorageLease_ModelView()
            with self._req_ctx(user=self.user, json_data={'size': 40}):
                g.user = self.user
                body = _body(view.resize(lease.id))
            self.assertEqual(body['status'], 0)
            db.session.refresh(lease)
            self.assertEqual(lease.size, 40.0)
            # 仅可扩容：缩小被业务拒绝
            with self._req_ctx(user=self.user, json_data={'size': 30}):
                g.user = self.user
                resp = view.resize(lease.id)
            self.assertEqual(_status(resp), 400)
            self.assertIn('仅支持扩容', _body(resp)['message'])
            with self._req_ctx(user=self.user, json_data={}):
                g.user = self.user
                body = _body(view.release(lease.id))
            self.assertEqual(body['status'], 0)
            self.assertEqual(body['result']['lease']['status'], 'released')

    def test_non_owner_cannot_resize_or_release(self):
        other = MyUser(username='%s-other2' % USERNAME, email='other2@example.com', active=True,
                       first_name='o', last_name='o')
        db.session.add(other)
        db.session.commit()
        self.addCleanup(self._cleanup_other, other.id)
        k8s = _mk_k8s()
        lease = storage.create_lease(db.session, other, 'ws', 'dev', 20, k8s_client=k8s)
        view = StorageLease_ModelView()
        with self._req_ctx(user=self.user, json_data={'size': 40}), \
             mock.patch('myapp.utils.rental.storage.cluster_k8s', return_value=k8s):
            g.user = self.user
            resp = view.resize(lease.id)
            self.assertEqual(_status(resp), 400)
            self.assertIn('无权操作', _body(resp)['message'])
            resp = view.release(lease.id)
            self.assertEqual(_status(resp), 400)

    def _cleanup_other(self, uid):
        db.session.rollback()
        for lease in db.session.query(StorageLease).filter(StorageLease.user_id == uid).all():
            db.session.delete(lease)
        db.session.execute(db.text('DELETE FROM ab_user_role WHERE user_id = :uid'), {'uid': uid})
        db.session.query(MyUser).filter(MyUser.id == uid).delete()
        db.session.commit()

    def test_pre_add_assigns_owner_and_post_add_applies_pvc(self):
        k8s = _mk_k8s()
        item = StorageLease(name='ws', cluster='dev', is_workspace=True, size=20)
        view = StorageLease_ModelView()
        with self._req_ctx(user=self.user, json_data={}), \
             mock.patch('myapp.utils.rental.storage.cluster_k8s', return_value=k8s):
            g.user = self.user
            view.pre_add(item)
            self.assertEqual(item.user_id, self.user.id)
            db.session.add(item)
            db.session.flush()
            view.post_add(item)
        self.assertEqual(item.pvc_name, 'storagelease-%s' % item.id)
        k8s.v1.create_namespaced_persistent_volume_claim.assert_called_once()


if __name__ == '__main__':
    unittest.main()
