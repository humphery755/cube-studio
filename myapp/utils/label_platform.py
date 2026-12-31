"""标注平台（Label Studio）接入状态：入口是否配置、服务是否可达。"""
import logging

import requests

from myapp import conf

HEALTH_TIMEOUT = 3


def label_platform_status():
    """返回 {available, entry_url, service_url, reason}。

    LABEL_STUDIO_URL 是浏览器入口（同源路径 /labelstudio/ 需网关转发到 Label Studio），空表示当前环境未接入；
    LABEL_STUDIO_HOST 是后端可达的服务地址，配置后探测 /health 确认服务在线。
    """
    entry_url = (conf.get('LABEL_STUDIO_URL') or '').strip()
    service_url = (conf.get('LABEL_STUDIO_HOST') or '').strip()
    if not entry_url:
        return {
            'available': False, 'entry_url': '', 'service_url': service_url,
            'reason': '标注平台未接入当前环境（未配置入口 LABEL_STUDIO_URL）',
        }
    if service_url:
        health_url = service_url.rstrip('/') + '/health'
        try:
            resp = requests.get(health_url, timeout=HEALTH_TIMEOUT)
        except requests.RequestException as e:
            logging.error("标注平台服务不可达: %s, %s", health_url, e)
            return {
                'available': False, 'entry_url': entry_url, 'service_url': service_url,
                'reason': '标注平台服务不可达（%s）：%s' % (service_url, e),
            }
        if resp.status_code != 200:
            logging.error("标注平台健康检查异常: %s, HTTP %s", health_url, resp.status_code)
            return {
                'available': False, 'entry_url': entry_url, 'service_url': service_url,
                'reason': '标注平台服务健康检查异常（%s）：HTTP %s' % (service_url, resp.status_code),
            }
    return {'available': True, 'entry_url': entry_url, 'service_url': service_url, 'reason': ''}
