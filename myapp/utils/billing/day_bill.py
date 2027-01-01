"""日结账单：按自然日读取 OpenCost 成本分摊（按 pod）→ 每用户一条本地日结账单。

幂等：同一用户 + 同一日期只生成一条日结账单（Bill，expand.bill_type='day_bill'），重复执行返回既有账单。
成本与单价来自 OpenCost（不本地计价）；本表是平台侧每日费用与 pod 明细记录（L36-7 / DOC-29）。
"""
import datetime
import json

from myapp import db
from myapp.models.model_bill import Bill
from myapp.security import MyUser
from myapp.utils.billing import metering

BILL_TYPE = 'day_bill'
DETAILS_MAX_LEN = 2000  # Bill.details 列宽 varchar(2000)


def bill_order_id(date_str, user_id):
    """日结账单号（按用户+日期确定性生成，便于重复执行定位同一条）。"""
    return 'DB%s-%s' % (date_str.replace('-', ''), user_id)


def existing_day_bill(user_id, date_str, session=None):
    """查询该用户当日已有日结账单（expand.bill_type=day_bill）。"""
    session = session or db.session
    rows = session.query(Bill).filter(Bill.user_id == user_id, Bill.date == date_str).all()
    for row in rows:
        if row.bill_type == BILL_TYPE:
            return row
    return None


def _detail_entry(row):
    """OpenCost pod allocation 行 → 账单明细项（压缩体积，控制 details 列宽）。"""
    minutes = float(row.get('minutes', 0) or 0)
    return {
        'pod': row.get('pod', '') or row.get('name', ''),
        'namespace': row.get('namespace', ''),
        'hours': round(minutes / 60.0, 4),
        'cpu_h': round(float(row.get('cpu_core_hours', 0) or 0), 4),
        'mem_h': round(float(row.get('ram_gb_hours', 0) or 0), 4),
        'gpu_h': round(float(row.get('gpu_hours', 0) or 0), 4),
        'cost': round(float(row.get('total_cost', 0) or 0), 2),
    }


def _serialize_details(entries, expand):
    """序列化 pod 明细到 details（<=2000 字符）；超长时完整明细落 expand，details 标 truncated。"""
    text = json.dumps(entries, ensure_ascii=False)
    if len(text) <= DETAILS_MAX_LEN:
        return text, expand
    expand['details_full'] = entries
    keep = list(entries)
    while True:
        payload = {'truncated': True, 'total': len(entries), 'items': keep}
        text = json.dumps(payload, ensure_ascii=False)
        if len(text) <= DETAILS_MAX_LEN or not keep:
            return text, expand
        keep = keep[:-1]


def build_day_bill(user_id, date_str, usage_rows, summary, session=None, now=None):
    """为单个用户生成日结账单；已存在则直接返回既有账单（幂等）。返回 (bill, created)。"""
    session = session or db.session
    existing = existing_day_bill(user_id, date_str, session=session)
    if existing is not None:
        return existing, False
    now = now or datetime.datetime.now()
    entries = [_detail_entry(row) for row in usage_rows]
    expand = {
        'bill_type': BILL_TYPE,
        'source': 'opencost',
        'pod_count': summary['pod_count'],
        'cpu_core_hours': summary['cpu_core_hours'],
        'ram_gb_hours': summary['ram_gb_hours'],
        'gpu_hours': summary['gpu_hours'],
        'generated_at': now.strftime(metering.TIME_FORMAT),
    }
    details, expand = _serialize_details(entries, expand)
    bill = Bill(
        user_id=user_id,
        bill_id=bill_order_id(date_str, user_id),
        status='unpaid',
        date=date_str,
        amount=str(summary['total_cost']),
        discount_amount='0',
        voucher='0',
        balance_payment='0',
        details=details,
        expand=json.dumps(expand, ensure_ascii=False),
    )
    session.add(bill)
    return bill, True


def generate_day_bills(date_str, user_id=None, session=None, now=None):
    """生成指定自然日的日结账单（全部用户或指定用户），返回生成的/既有账单列表。

    数据来源：OpenCost 当日 pod allocation（归属用户名 → MyUser）；无归属用户的 allocation 不计个人账单。
    """
    session = session or db.session
    groups = {}
    for row in metering.day_usage(date_str):
        username = row.get('user', '')
        if username:
            groups.setdefault(username, []).append(row)
    if not groups:
        return []
    users = {user.username: user for user in
             session.query(MyUser).filter(MyUser.username.in_(list(groups))).all()}
    bills = []
    try:
        for username, rows in groups.items():
            user = users.get(username)
            if user is None:
                continue
            if user_id is not None and user.id != user_id:
                continue
            summary = metering.sum_rows(rows)
            bill, _created = build_day_bill(user.id, date_str, rows, summary, session=session, now=now)
            bills.append(bill)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return bills
