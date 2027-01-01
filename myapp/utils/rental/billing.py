"""算力租赁计费接口抽象（薄适配层）：不自研计费引擎。

计费/账单引擎由 WP-B1 选定的开源计费系统承接（Lago AGPL-3.0 / Kill Bill Apache-2.0，由集成者接线）：
- RentalBillingBackend：租赁侧计费接口（按量结算 / 按天账单 / 存储分段账单）
- PlatformLedgerBackend（默认）：对接 §5.0 平台账本（Bill 表 + MyUser 余额，与 WP-B1
  myapp/utils/billing/ 同一账本），只做租赁费用计算与结算编排，不重复日结/充值/发票逻辑
- ExternalBillingBackend：转发给 `RENTAL_BILLING_CLIENT` 配置的开源计费客户端适配器
  （`module:attr`，实例或零参工厂）；配置缺失或客户端缺方法显式上抛
配置：RENTAL_BILLING_PROVIDER = 'platform'（默认）| 'external'
"""
import datetime
import importlib
import json

from myapp import app, db
from myapp.exceptions import MyappException
from myapp.models.model_bill import Bill
from myapp.security import MyUser

conf = app.config
TIME_FMT = '%Y-%m-%d %H:%M:%S'


def _fmt(moment):
    return moment.strftime(TIME_FMT)


def _parse_time(value):
    if not value:
        return None
    return datetime.datetime.strptime(value, TIME_FMT)


def used_seconds(instance, now=None):
    """累计运行秒数：已完成时段（expand.used_seconds）+ 本次运行中时段。"""
    now = now or datetime.datetime.now()
    used = float(instance.expand_dict.get('used_seconds', 0) or 0)
    if instance.status == 'running' and instance.start_time:
        start = _parse_time(instance.start_time)
        used += max(0.0, (now - start).total_seconds())
    return used


def on_demand_amount(instance, now=None):
    """按量费用 = 时长（小时） × price_per_hour，保留 2 位。"""
    hours = used_seconds(instance, now) / 3600.0
    return round(hours * float(instance.price_per_hour or 0), 2)


def daily_bills(instance, session=None):
    """该实例的全部按天账单（Bill 表 bill_type=rental，bill_id 前缀 rental_<id>_）。"""
    session = session or db.session
    prefix = 'rental_%s_' % instance.id
    rows = session.query(Bill).filter(Bill.bill_id.like(prefix + '%')).all()
    return [row for row in rows
            if row.bill_id and row.bill_id.startswith(prefix)
            and row.expand_dict.get('bill_type') == 'rental']


def is_arrears(instance):
    return bool(instance.expand_dict.get('arrears'))


def is_lease_arrears(lease):
    return bool(lease.expand_dict.get('arrears'))


class PlatformLedgerBackend:
    """默认后端：对接 §5.0 平台账本（Bill 表 + MyUser 余额）。"""

    @staticmethod
    def _owner(instance, session):
        user = getattr(instance, 'created_by', None)
        if user is None and instance.created_by_fk:
            user = session.query(MyUser).get(instance.created_by_fk)
        if user is None:
            raise MyappException('租赁实例缺少归属用户')
        return user

    @staticmethod
    def _mark_arrears(instance, reason, amount, now):
        expand = instance.expand_dict
        expand['arrears'] = True
        expand['arrears_reason'] = reason
        expand['arrears_amount'] = round(float(amount), 2)
        expand['arrears_at'] = _fmt(now)
        instance.expand = json.dumps(expand, ensure_ascii=False)

    @staticmethod
    def _mark_lease_arrears(lease, reason, amount, now):
        expand = lease.expand_dict
        expand['arrears'] = True
        expand['arrears_reason'] = reason
        expand['arrears_amount'] = round(float(amount), 2)
        expand['arrears_at'] = _fmt(now)
        lease.expand = json.dumps(expand, ensure_ascii=False)

    def ensure_daily_bill(self, instance, date_str=None, session=None):
        """按天计费：生成（或取已存在的）当日账单，金额 = price_per_hour × 24；同实例同日唯一。"""
        if instance.charge_mode != 'daily':
            raise MyappException('仅按天计费实例生成按天账单')
        session = session or db.session
        date_str = date_str or datetime.datetime.now().strftime('%Y-%m-%d')
        bill_id = 'rental_%s_%s' % (instance.id, date_str)
        existing = session.query(Bill).filter(Bill.bill_id == bill_id).first()
        if existing is not None:
            return existing
        amount = round(float(instance.price_per_hour or 0) * 24, 2)
        bill = Bill(
            user_id=instance.created_by_fk,
            bill_id=bill_id,
            status='unpaid',
            date=date_str,
            amount=str(amount),
            discount_amount='0',
            voucher='0',
            balance_payment='0',
            details='算力租赁 %s 按天计费' % (instance.pod_name or instance.id),
            expand=json.dumps({'bill_type': 'rental', 'rental_instance_id': instance.id,
                               'charge_mode': 'daily'}, ensure_ascii=False),
        )
        session.add(bill)
        session.commit()
        return bill

    def charge_instance(self, instance, now=None, session=None):
        """按量：只扣自上次已结算（expand.billed_seconds）以来的新增时长；
        按天：结算 Bill 表中该实例未支付账单；余额不足标记欠费并交由定时任务释放。
        """
        session = session or db.session
        now = now or datetime.datetime.now()
        if instance.charge_mode == 'on_demand':
            total_seconds = used_seconds(instance, now)
            billed_seconds = float(instance.expand_dict.get('billed_seconds', 0) or 0)
            delta_seconds = max(0.0, total_seconds - billed_seconds)
            amount = round(delta_seconds / 3600.0 * float(instance.price_per_hour or 0), 2)
            if amount <= 0:
                return {'amount': 0.0, 'charged': False, 'arrears': is_arrears(instance), 'balance': None}
            user = self._owner(instance, session)
            try:
                balance = user.deduct_balance(amount, session=session)
            except ValueError as e:
                self._mark_arrears(instance, str(e), amount, now)
                session.commit()
                return {'amount': amount, 'charged': False, 'arrears': True, 'balance': None}
            expand = instance.expand_dict
            expand['billed_seconds'] = total_seconds
            expand['arrears'] = False
            instance.expand = json.dumps(expand, ensure_ascii=False)
            session.commit()
            return {'amount': amount, 'charged': True, 'arrears': False, 'balance': balance}

        if instance.charge_mode == 'daily':
            bills = sorted([bill for bill in daily_bills(instance, session) if bill.status != 'paid'],
                           key=lambda bill: bill.bill_id)
            user = self._owner(instance, session)
            total = 0.0
            balance = None
            for bill in bills:
                amount = round(float(bill.amount or 0), 2)
                if amount <= 0:
                    continue
                try:
                    balance = user.deduct_balance(amount, session=session)
                except ValueError as e:
                    self._mark_arrears(instance, str(e), amount, now)
                    session.commit()
                    return {'amount': amount, 'charged': False, 'arrears': True, 'balance': None}
                bill.status = 'paid'
                bill.balance_payment = str(amount)
                total += amount
            if total > 0:
                expand = instance.expand_dict
                expand['arrears'] = False
                instance.expand = json.dumps(expand, ensure_ascii=False)
                session.commit()
                return {'amount': round(total, 2), 'charged': True, 'arrears': False, 'balance': balance}
            return {'amount': 0.0, 'charged': False, 'arrears': is_arrears(instance), 'balance': None}

        raise MyappException('未知计费方式 %s' % instance.charge_mode)

    def charge_lease_unpaid_bills(self, lease, now=None, session=None):
        """存储租赁分段账单扣余额；余额不足标记盘欠费，由定时任务按用户释放。"""
        session = session or db.session
        now = now or datetime.datetime.now()
        prefix = 'storagelease_%s_' % lease.id
        rows = session.query(Bill).filter(Bill.bill_id.like(prefix + '%')).all()
        bills = sorted([row for row in rows
                        if row.bill_id and row.bill_id.startswith(prefix)
                        and row.expand_dict.get('bill_type') == 'storage_lease'
                        and row.status != 'paid'], key=lambda row: row.bill_id)
        if not bills:
            return {'amount': 0.0, 'charged': False, 'arrears': is_lease_arrears(lease), 'balance': None}
        user = lease.user or session.query(MyUser).get(lease.user_id)
        if user is None:
            raise MyappException('存储盘缺少归属用户')
        total = 0.0
        balance = None
        for bill in bills:
            amount = round(float(bill.amount or 0), 2)
            if amount <= 0:
                continue
            try:
                balance = user.deduct_balance(amount, session=session)
            except ValueError as e:
                self._mark_lease_arrears(lease, str(e), amount, now)
                session.commit()
                return {'amount': amount, 'charged': False, 'arrears': True, 'balance': None}
            bill.status = 'paid'
            bill.balance_payment = str(amount)
            total += amount
        if total > 0:
            expand = lease.expand_dict
            expand['arrears'] = False
            lease.expand = json.dumps(expand, ensure_ascii=False)
            session.commit()
            return {'amount': round(total, 2), 'charged': True, 'arrears': False, 'balance': balance}
        return {'amount': 0.0, 'charged': False, 'arrears': is_lease_arrears(lease), 'balance': None}


class ExternalBillingBackend:
    """转发到 B1 集成的开源计费客户端（Lago / Kill Bill 适配器），协议为同名方法。"""

    def __init__(self, client):
        self.client = client

    def _call(self, method, *args, **kwargs):
        func = getattr(self.client, method, None)
        if not callable(func):
            raise MyappException('外部计费客户端缺少方法 %s' % method)
        return func(*args, **kwargs)

    def ensure_daily_bill(self, instance, date_str=None, session=None):
        return self._call('ensure_daily_bill', instance, date_str=date_str, session=session)

    def charge_instance(self, instance, now=None, session=None):
        return self._call('charge_instance', instance, now=now, session=session)

    def charge_lease_unpaid_bills(self, lease, now=None, session=None):
        return self._call('charge_lease_unpaid_bills', lease, now=now, session=session)


def _load_external_client(spec):
    if not spec:
        raise MyappException('RENTAL_BILLING_PROVIDER=external 但未配置 RENTAL_BILLING_CLIENT')
    if ':' not in spec:
        raise MyappException("RENTAL_BILLING_CLIENT 需为 'module:attr' 格式：%s" % spec)
    module_name, attr = spec.split(':', 1)
    module = importlib.import_module(module_name)
    factory = getattr(module, attr)
    return factory() if isinstance(factory, type) else factory


def get_backend():
    provider = conf.get('RENTAL_BILLING_PROVIDER', 'platform')
    if provider == 'platform':
        return PlatformLedgerBackend()
    if provider == 'external':
        return ExternalBillingBackend(_load_external_client(conf.get('RENTAL_BILLING_CLIENT', '')))
    raise MyappException('未知 RENTAL_BILLING_PROVIDER：%s' % provider)


def ensure_daily_bill(instance, date_str=None, session=None):
    return get_backend().ensure_daily_bill(instance, date_str=date_str, session=session)


def charge_instance(instance, now=None, session=None):
    return get_backend().charge_instance(instance, now=now, session=session)


def charge_lease_unpaid_bills(lease, now=None, session=None):
    return get_backend().charge_lease_unpaid_bills(lease, now=now, session=session)
