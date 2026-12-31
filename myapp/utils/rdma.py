"""RDMA 资源下发：与 job-template launcher 的消费语义对齐。

- 申请数非 0 → 容器 env 恒下发 KFJ_TASK_RESOURCE_RDMA / RDMA_RESOURCE_NAME（launcher 读这两项）；
- pod 自身申请扩展资源仅在 RDMA_RESOURCE_NAME 已配置时；未配置记 WARNING，不静默
  （与 pipeline 既有契约 test_pipeline_gpu_env.test_rdma_env_when_config_empty 一致）。
"""
import logging

from myapp import conf
from myapp.exceptions import MyappException

logger = logging.getLogger(__name__)


def parse_rdma_count(resource_rdma):
    text = str(resource_rdma if resource_rdma is not None else '').strip()
    if text in ('', '0'):
        return 0
    try:
        count = int(text)
    except ValueError:
        raise MyappException('resource_rdma 必须是非负整数，当前值：%s' % text)
    if count < 0:
        raise MyappException('resource_rdma 必须是非负整数，当前值：%s' % text)
    return count


def rdma_resource_name():
    return str(conf.get('RDMA_RESOURCE_NAME', '') or '').strip()


def rdma_env_items(resource_rdma):
    count = parse_rdma_count(resource_rdma)
    if count == 0:
        return []
    return [('KFJ_TASK_RESOURCE_RDMA', str(count)),
            ('RDMA_RESOURCE_NAME', rdma_resource_name())]


def rdma_resource_requests(resource_rdma):
    count = parse_rdma_count(resource_rdma)
    if count == 0:
        return {}
    name = rdma_resource_name()
    if not name:
        logger.warning('已申请 RDMA %d 但平台未配置 RDMA_RESOURCE_NAME，pod 不申请 RDMA 扩展资源', count)
        return {}
    return {name: count}
