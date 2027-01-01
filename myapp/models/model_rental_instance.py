import datetime
import json

from flask_appbuilder import Model
from sqlalchemy import Boolean, Column, Float, Integer, String, Text

from myapp.models.base import MyappModelBase
from myapp.models.helpers import AuditMixinNullable


# 算力租赁实例（租用实例）：独立于 Notebook 的独立 Pod，按量（时长 × 单价）或按天（读 Bill 表）计费。
# 状态机：created → running ⇄ stopped → released；非法迁移由 utils/rental/instance.py 显式拒绝。
class RentalInstance(Model, AuditMixinNullable, MyappModelBase):
    __tablename__ = 'rental_instance'

    id = Column(Integer, primary_key=True, comment='id主键')
    rental_type = Column(String(50), nullable=False, default='single_gpu', comment='租赁类型：single_gpu 单卡 / whole_machine 整机')
    charge_mode = Column(String(50), nullable=False, default='on_demand', comment='计费方式：on_demand 按量 / daily 按天')
    price_per_hour = Column(Float, nullable=False, default=0, comment='每小时单价（按量计费）')
    price_text = Column(String(200), nullable=False, default='', comment='价格描述文本')
    auto_renew = Column(Boolean, nullable=False, default=False, comment='是否自动续费')
    image_category = Column(String(50), nullable=False, default='ide', comment='镜像类目：ide/dev/model_market/inference/custom')
    image_config = Column(Text, nullable=True, default='{}', comment='镜像配置 JSON（image/command/args/env/ports 等）')
    resource_cpu = Column(String(100), nullable=False, default='1', comment='申请 CPU')
    resource_memory = Column(String(100), nullable=False, default='1G', comment='申请内存')
    resource_gpu = Column(String(100), nullable=False, default='0', comment='申请 GPU')
    status = Column(String(50), nullable=False, default='created', comment='状态：created/running/stopped/released')
    pod_name = Column(String(200), nullable=False, default='', comment='Pod 名称')
    namespace = Column(String(200), nullable=False, default='', comment='命名空间')
    host = Column(String(200), nullable=False, default='', comment='入口域名')
    url = Column(String(500), nullable=False, default='', comment='访问地址')
    ssh_host = Column(String(200), nullable=False, default='', comment='SSH 主机')
    ssh_port = Column(Integer, nullable=False, default=0, comment='SSH 端口')
    ssh_user = Column(String(100), nullable=False, default='root', comment='SSH 用户')
    ssh_password = Column(String(200), nullable=False, default='', comment='SSH 密码')
    storage_lease_id = Column(String(200), nullable=False, default='', comment='绑定的共享盘（逗号分隔，预留）')
    start_time = Column(String(200), nullable=False, default='', comment='最近开机时间')
    stop_time = Column(String(200), nullable=False, default='', comment='最近关机时间')
    release_time = Column(String(200), nullable=False, default='', comment='释放时间')
    expand = Column(Text, nullable=True, default='{}', comment='扩展参数')

    def __repr__(self):
        return self.pod_name or str(self.id)

    @property
    def expand_dict(self):
        """expand 字段 JSON 解析；非法 JSON 属于数据损坏，直接上抛。"""
        return json.loads(self.expand) if self.expand else {}

    @property
    def image_config_dict(self):
        return json.loads(self.image_config) if self.image_config else {}

    @property
    def cluster_name(self):
        return self.expand_dict.get('cluster') or ''

    @property
    def duration_hours(self):
        """累计运行时长（小时）：已完成时段（expand.used_seconds）+ 本次运行中时段。"""
        used_seconds = float(self.expand_dict.get('used_seconds', 0) or 0)
        if self.status == 'running' and self.start_time:
            start = datetime.datetime.strptime(self.start_time, '%Y-%m-%d %H:%M:%S')
            used_seconds += max(0.0, (datetime.datetime.now() - start).total_seconds())
        return round(used_seconds / 3600.0, 4)

    @property
    def on_demand_price(self):
        return round(self.duration_hours * float(self.price_per_hour or 0), 2)

    @property
    def daily_price(self):
        """按天计费：从账单 Bill 表读取该实例最新一条按天账单金额（与计量计费打通）。"""
        if not self.id:
            return 0.0
        from myapp import db
        from myapp.models.model_bill import Bill
        prefix = 'rental_%s_' % self.id
        rows = db.session.query(Bill).filter(Bill.bill_id.like(prefix + '%')).all()
        rental_bills = [row for row in rows
                        if row.bill_id and row.bill_id.startswith(prefix)
                        and row.expand_dict.get('bill_type') == 'rental']
        if not rental_bills:
            return 0.0
        latest = sorted(rental_bills, key=lambda row: row.bill_id)[-1]
        return round(float(latest.amount or 0), 2)

    @property
    def price(self):
        if self.charge_mode == 'daily':
            return self.daily_price
        return self.on_demand_price
