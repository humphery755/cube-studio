"""算力租赁定时任务：自动续费（按量结算 / 按天账单）与欠费释放。"""
import logging

from myapp.tasks.celery_app import celery_app
from myapp.utils.celery import session_scope

logger = logging.getLogger(__name__)


@celery_app.task(name='task.rental_auto_renew', bind=True)
def rental_auto_renew(task=None):
    """定时结算：运行中实例按量扣余额 / 按天续费生成并支付当日账单；存储盘未付分段账单扣余额。"""
    from myapp.models.model_rental_instance import RentalInstance
    from myapp.models.model_storage_lease import StorageLease
    from myapp.utils.rental import billing, require_enabled

    require_enabled()
    summary = {'instances': 0, 'charged': 0, 'arrears': 0,
               'leases': 0, 'leases_charged': 0, 'lease_arrears': 0}
    with session_scope(nullpool=True) as session:
        instances = session.query(RentalInstance).filter(RentalInstance.status == 'running').all()
        for instance in instances:
            summary['instances'] += 1
            if instance.charge_mode == 'daily' and instance.auto_renew:
                billing.ensure_daily_bill(instance, session=session)
            result = billing.charge_instance(instance, session=session)
            if result['charged']:
                summary['charged'] += 1
            if result['arrears']:
                summary['arrears'] += 1
        leases = session.query(StorageLease).filter(StorageLease.status == 'active').all()
        for lease in leases:
            summary['leases'] += 1
            result = billing.charge_lease_unpaid_bills(lease, session=session)
            if result['charged']:
                summary['leases_charged'] += 1
            if result['arrears']:
                summary['lease_arrears'] += 1
    return summary


@celery_app.task(name='task.rental_arrears_release', bind=True)
def rental_arrears_release(task=None):
    """欠费释放：已标记欠费的租赁实例释放 Pod；欠费的存储盘按用户释放（删数据）。"""
    from myapp.models.model_rental_instance import RentalInstance
    from myapp.models.model_storage_lease import StorageLease
    from myapp.utils.rental import billing, require_enabled, storage
    from myapp.utils.rental import instance as rental_instance

    require_enabled()
    summary = {'instances_released': [], 'leases_released': []}
    with session_scope(nullpool=True) as session:
        instances = session.query(RentalInstance).filter(
            RentalInstance.status.in_(['created', 'running', 'stopped'])).all()
        for instance in instances:
            if billing.is_arrears(instance):
                rental_instance.release_instance(instance, session=session)
                summary['instances_released'].append(instance.id)
        leases = session.query(StorageLease).filter(StorageLease.status == 'active').all()
        for lease in leases:
            result = billing.charge_lease_unpaid_bills(lease, session=session)
            if result['arrears']:
                storage.release_lease(session, lease)
                summary['leases_released'].append(lease.id)
    return summary
