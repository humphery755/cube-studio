"""算力租赁计费（WP-B2）：按量（时长×单价）、按天（读 Bill 表）、余额扣减与欠费标记、定时自动续费/欠费释放。"""
import datetime
import json
import os
import sys
import unittest
from contextlib import contextmanager
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'tests'))
from phase1_env import ensure_mysql_service

ensure_mysql_service()

from myapp import app, conf, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.models.model_pod import Pod
from myapp.models.model_rental_instance import RentalInstance
from myapp.models.model_storage_lease import StorageLease
from myapp.security import MyUser
from myapp.tasks import rental as rental_tasks
from myapp.utils.rental import billing

USERNAME = 'rental-billing-test'
BASE_CONF = {
    'ENABLE_RENTAL': True,
    'RENTAL_NAMESPACE': 'rental',
    'RENTAL_WORKSPACE_FREE_GB': 20,
    'RENTAL_DATADISK_PRICE_PER_GB_HOUR': 1.0,
    'RENTAL_STORAGE_MAX': 10000,
    'RENTAL_PRICES': {'V100': 16.0},
    'CLUSTERS': {
        'dev': {'NAME': 'dev', 'KUBECONFIG': '/tmp/dev-kubeconfig', 'HOST': 'rental.example.com'},
    },
    'ENVIRONMENT': 'dev',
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


def _make_user(balance=100.0):
    user = MyUser(username=USERNAME, email='%s@example.com' % USERNAME, active=True,
                  first_name=USERNAME, last_name=USERNAME,
                  balance=json.dumps({'balance': balance}))
    db.session.add(user)
    db.session.commit()
    return user


def _mk_k8s():
    k8s = mock.Mock()
    return k8s


class RentalBillingTestBase(unittest.TestCase):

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

    def _mk_instance(self, charge_mode='on_demand', price_per_hour=16.0, status='running',
                     start_time='', expand='{}', auto_renew=False):
        inst = RentalInstance(
            rental_type='single_gpu', charge_mode=charge_mode, price_per_hour=price_per_hour,
            status=status, start_time=start_time, expand=expand, auto_renew=auto_renew,
            created_by_fk=self.user.id, image_config='{"image": "x"}', namespace='rental')
        db.session.add(inst)
        db.session.commit()
        return inst


class OnDemandBillingTest(RentalBillingTestBase):

    def test_on_demand_amount_formula(self):
        inst = self._mk_instance(status='running', start_time='2027-01-01 00:00:00',
                                 expand=json.dumps({'used_seconds': 0, 'cluster': 'dev'}))
        now = datetime.datetime(2027, 1, 1, 2, 30, 0)
        self.assertEqual(billing.on_demand_amount(inst, now=now), 40.0)

    def test_model_duration_and_price_for_stopped_instance(self):
        inst = self._mk_instance(charge_mode='on_demand', price_per_hour=16.0, status='stopped',
                                 expand=json.dumps({'used_seconds': 9000}))
        self.assertEqual(inst.duration_hours, 2.5)
        self.assertEqual(inst.on_demand_price, 40.0)
        self.assertEqual(inst.price, 40.0)

    def test_charge_only_bills_delta_and_advances_billed_seconds(self):
        t0 = datetime.datetime(2027, 1, 1, 0, 0, 0)
        inst = self._mk_instance(status='running', start_time=t0.strftime('%Y-%m-%d %H:%M:%S'),
                                 expand=json.dumps({'used_seconds': 0, 'cluster': 'dev'}))
        res = billing.charge_instance(inst, now=t0 + datetime.timedelta(hours=1))
        self.assertTrue(res['charged'])
        self.assertAlmostEqual(res['amount'], 16.0, places=2)
        self.assertAlmostEqual(self.user.get_balance(), 84.0, places=2)
        self.assertAlmostEqual(inst.expand_dict['billed_seconds'], 3600.0, places=2)
        # 同一时间点重复结算不重复扣费
        res2 = billing.charge_instance(inst, now=t0 + datetime.timedelta(hours=1))
        self.assertFalse(res2['charged'])
        self.assertEqual(res2['amount'], 0.0)
        self.assertAlmostEqual(self.user.get_balance(), 84.0, places=2)
        # 再多跑 1 小时只扣新增的 1 小时
        res3 = billing.charge_instance(inst, now=t0 + datetime.timedelta(hours=2))
        self.assertTrue(res3['charged'])
        self.assertAlmostEqual(res3['amount'], 16.0, places=2)
        self.assertAlmostEqual(self.user.get_balance(), 68.0, places=2)

    def test_insufficient_balance_marks_arrears(self):
        self.user.deduct_balance(95.0)
        t0 = datetime.datetime(2027, 1, 1, 0, 0, 0)
        inst = self._mk_instance(status='running', start_time=t0.strftime('%Y-%m-%d %H:%M:%S'),
                                 expand=json.dumps({'used_seconds': 0, 'cluster': 'dev'}))
        res = billing.charge_instance(inst, now=t0 + datetime.timedelta(hours=1))
        self.assertFalse(res['charged'])
        self.assertTrue(res['arrears'])
        self.assertAlmostEqual(self.user.get_balance(), 5.0, places=2)
        self.assertTrue(billing.is_arrears(inst))
        # 欠费时不推进 billed_seconds，充值后再次结算补扣
        self.assertAlmostEqual(inst.expand_dict.get('billed_seconds', 0), 0.0, places=2)
        self.user.add_balance(20.0)
        res2 = billing.charge_instance(inst, now=t0 + datetime.timedelta(hours=1))
        self.assertTrue(res2['charged'])
        self.assertFalse(billing.is_arrears(inst))


class DailyBillingTest(RentalBillingTestBase):

    def test_ensure_daily_bill_and_model_reads_bill_table(self):
        inst = self._mk_instance(charge_mode='daily', price_per_hour=16.0, status='running')
        bill = billing.ensure_daily_bill(inst, date_str='2027-01-01')
        self.assertEqual(bill.bill_id, 'rental_%s_2027-01-01' % inst.id)
        self.assertEqual(bill.bill_type, 'rental')
        self.assertEqual(bill.status, 'unpaid')
        self.assertEqual(float(bill.amount), 384.0)
        # 幂等：同一天不重复建账单
        same = billing.ensure_daily_bill(inst, date_str='2027-01-01')
        self.assertEqual(same.id, bill.id)
        self.assertEqual(len(billing.daily_bills(inst)), 1)
        # 按天费用从 Bill 表读取
        self.assertEqual(inst.daily_price, 384.0)
        self.assertEqual(inst.price, 384.0)

    def test_daily_charge_pays_bill_from_balance(self):
        self.user.add_balance(900.0)
        inst = self._mk_instance(charge_mode='daily', price_per_hour=16.0, status='running')
        bill = billing.ensure_daily_bill(inst, date_str='2027-01-01')
        res = billing.charge_instance(inst)
        self.assertTrue(res['charged'])
        self.assertAlmostEqual(res['amount'], 384.0, places=2)
        db.session.refresh(bill)
        self.assertEqual(bill.status, 'paid')
        self.assertEqual(float(bill.balance_payment), 384.0)
        self.assertAlmostEqual(self.user.get_balance(), 616.0, places=2)
        # 已支付账单不重复扣费
        res2 = billing.charge_instance(inst)
        self.assertFalse(res2['charged'])

    def test_daily_insufficient_marks_arrears(self):
        self.user.deduct_balance(97.0)
        inst = self._mk_instance(charge_mode='daily', price_per_hour=16.0, status='running')
        billing.ensure_daily_bill(inst, date_str='2027-01-01')
        res = billing.charge_instance(inst)
        self.assertFalse(res['charged'])
        self.assertTrue(res['arrears'])
        self.assertTrue(billing.is_arrears(inst))
        self.assertAlmostEqual(self.user.get_balance(), 3.0, places=2)


class StorageLeaseBillingTest(RentalBillingTestBase):

    def _mk_lease_with_bill(self, amount, suffix='20270101000000'):
        lease = StorageLease(name='ws', user_id=self.user.id, cluster='dev', is_workspace=True,
                             size=30, mount_path='/mnt/x', pvc_name='storagelease-tmp', status='active',
                             expand='{}')
        db.session.add(lease)
        db.session.flush()
        bill = Bill(user_id=self.user.id, bill_id='storagelease_%s_%s' % (lease.id, suffix),
                    status='unpaid', date='2027-01-01 00:00:00', amount=str(amount),
                    details='', expand=json.dumps({'bill_type': 'storage_lease',
                                                   'storage_lease_id': lease.id}))
        db.session.add(bill)
        db.session.commit()
        return lease, bill

    def test_charge_lease_unpaid_bills_deducts_balance(self):
        lease, bill = self._mk_lease_with_bill(10.0)
        res = billing.charge_lease_unpaid_bills(lease)
        self.assertTrue(res['charged'])
        self.assertAlmostEqual(res['amount'], 10.0, places=2)
        db.session.refresh(bill)
        self.assertEqual(bill.status, 'paid')
        self.assertAlmostEqual(self.user.get_balance(), 90.0, places=2)

    def test_charge_lease_unpaid_bills_insufficient_marks_arrears(self):
        self.user.deduct_balance(98.0)
        lease, bill = self._mk_lease_with_bill(10.0)
        res = billing.charge_lease_unpaid_bills(lease)
        self.assertTrue(res['arrears'])
        self.assertTrue(billing.is_lease_arrears(lease))
        self.assertAlmostEqual(self.user.get_balance(), 2.0, places=2)


class RentalTaskTest(RentalBillingTestBase):

    def _session_scope_patch(self):
        @contextmanager
        def fake_session_scope(nullpool=True):
            yield db.session
        return mock.patch.object(rental_tasks, 'session_scope', fake_session_scope)

    def test_auto_renew_creates_and_pays_daily_bill(self):
        self.user.add_balance(900.0)
        inst = self._mk_instance(charge_mode='daily', price_per_hour=16.0, status='running',
                                 auto_renew=True, expand=json.dumps({'cluster': 'dev', 'used_seconds': 0}))
        with self._session_scope_patch():
            summary = rental_tasks.rental_auto_renew.run()
        self.assertEqual(summary['instances'], 1)
        self.assertEqual(summary['charged'], 1)
        bills = billing.daily_bills(inst)
        self.assertEqual(len(bills), 1)
        self.assertEqual(bills[0].status, 'paid')
        # 用户初始 100 + 充值 900 = 1000，扣当日 384
        self.assertAlmostEqual(self.user.get_balance(), 1000.0 - 384.0, places=2)

    def test_auto_renew_charges_on_demand_running(self):
        t0 = datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(hours=1)
        inst = self._mk_instance(status='running', start_time=t0.strftime('%Y-%m-%d %H:%M:%S'),
                                 expand=json.dumps({'cluster': 'dev', 'used_seconds': 0}),
                                 auto_renew=False)
        with self._session_scope_patch():
            summary = rental_tasks.rental_auto_renew.run()
        self.assertEqual(summary['charged'], 1)
        self.assertAlmostEqual(self.user.get_balance(), 84.0, delta=0.1)

    def test_arrears_release_releases_instance(self):
        inst = self._mk_instance(status='running', start_time='2027-01-01 00:00:00',
                                 expand=json.dumps({'cluster': 'dev', 'used_seconds': 0,
                                                    'arrears': True, 'runtime': 'active'}))
        inst.pod_name = 'rental-%s' % inst.id
        db.session.commit()
        k8s = _mk_k8s()
        with self._session_scope_patch(), \
             mock.patch('myapp.utils.rental.K8s', return_value=k8s):
            summary = rental_tasks.rental_arrears_release.run()
        self.assertIn(inst.id, summary['instances_released'])
        db.session.refresh(inst)
        self.assertEqual(inst.status, 'released')

    def test_arrears_release_releases_storage_lease(self):
        self.user.deduct_balance(100.0)
        lease, bill = StorageLeaseBillingTest._mk_lease_with_bill(self, 10.0)
        lease.pvc_name = 'storagelease-%s' % lease.id
        db.session.commit()
        k8s = _mk_k8s()
        with self._session_scope_patch(), \
             mock.patch('myapp.utils.rental.K8s', return_value=k8s):
            summary = rental_tasks.rental_arrears_release.run()
        self.assertIn(lease.id, summary['leases_released'])
        db.session.refresh(lease)
        self.assertEqual(lease.status, 'released')


class BillingProviderTest(RentalBillingTestBase):
    """计费后端抽象：默认走平台账本（§5.0 Bill/余额），可切换 B1 开源计费客户端适配器（显式拒绝缺失配置）。"""

    def test_default_provider_is_platform_ledger(self):
        backend = billing.get_backend()
        self.assertIsInstance(backend, billing.PlatformLedgerBackend)

    def test_external_provider_requires_client_config(self):
        with mock.patch.dict(conf, {'RENTAL_BILLING_PROVIDER': 'external', 'RENTAL_BILLING_CLIENT': ''}):
            with self.assertRaises(MyappException):
                billing.get_backend()

    def test_unknown_provider_rejected(self):
        with mock.patch.dict(conf, {'RENTAL_BILLING_PROVIDER': 'nope'}):
            with self.assertRaises(MyappException):
                billing.get_backend()

    def test_external_backend_delegates_to_client(self):
        client = mock.Mock()
        client.charge_instance.return_value = {'amount': 1.0, 'charged': True, 'arrears': False, 'balance': 9.0}
        backend = billing.ExternalBillingBackend(client)
        res = backend.charge_instance(mock.Mock(), now=datetime.datetime(2027, 1, 1))
        client.charge_instance.assert_called_once()
        self.assertTrue(res['charged'])

    def test_external_backend_missing_method_raises(self):
        backend = billing.ExternalBillingBackend(object())
        with self.assertRaises(MyappException):
            backend.charge_instance(mock.Mock())


if __name__ == '__main__':
    unittest.main()
