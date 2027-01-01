"""计费定时任务：task.day_bill 每天 03:10 生成昨日日结账单（数据源 OpenCost 成本分摊）。"""
import datetime
import logging

from myapp.tasks.celery_app import celery_app
from myapp.utils.billing.day_bill import generate_day_bills
from myapp.utils.celery import session_scope


@celery_app.task(name='task.day_bill', bind=True)
def day_bill(task):
    """生成昨日（自然日）所有用户的日结账单；同 user+date 幂等。"""
    date_str = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime('%Y-%m-%d')
    logging.info('============= begin run day_bill task, date=%s', date_str)
    with session_scope(nullpool=True) as dbsession:
        bills = generate_day_bills(date_str, session=dbsession)
    return {'date': date_str, 'bill_count': len(bills)}
