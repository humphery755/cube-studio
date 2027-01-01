"""计费工具包（WP-B1）：开源选型后的薄适配层，不自研计价/计量/账单引擎。

- opencost.py：OpenCost（CNCF，Apache-2.0）成本分摊 API 客户端与行归一化（计量与单价真源）
- metering.py：OpenCost allocation → 平台用量汇总（按用户/项目/日期/本月资源小时）
- day_bill.py：按日读取 OpenCost 成本 → 本地日结账单记录（同 user+date 幂等）
- lago.py：Lago（开源计量计费平台，API v1）客户端（客户/预付钱包/钱包交易/发票）
- pay_wechat.py / pay_alipay.py：微信支付（wechatpayv3）/ 支付宝（alipay-sdk-python）官方 SDK 适配
- recharge.py：充值订单（本地 bill 表）、渠道下单、回调、幂等入账
- payment.py：账单余额支付（本地账本 + Lago 钱包同步）
- quota_scenes.py：6 场景配额胶水（单任务/并行/历史任务总和，历史用量经 OpenCost 查询）

账本口径：平台预付余额真源保留本地账本（`MyUser.balance` + `bill` 表）——任务/租赁/账单扣减
要求与本地业务状态同事务且行锁（`MyUser._change_balance` with_for_update），§5.0 计费基础与
租赁计费默认后端均基于该账本；Lago 承接发票（审批通过后开具）并在配置后镜像钱包流水用于对账。
"""
import os

from myapp import conf


def conf_value(key):
    """配置取值：conf 优先、环境变量回退（.env.local 透传只进进程环境时也能读到）。"""
    value = conf.get(key)
    if isinstance(value, (dict, list)):
        return value
    if value is None or str(value).strip() == '':
        value = os.getenv(key, '')
    return str(value).strip()
