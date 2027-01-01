import copy
import logging
import math
import traceback

from flask import Markup,g,has_request_context
from flask_appbuilder.baseviews import expose_api
from jinja2 import Environment, BaseLoader, DebugUndefined
from myapp import app, appbuilder, db, cache, event_logger
from flask import request

from .baseFormApi import (
    MyappFormRestApi
)
from flask_appbuilder.actions import action
from flask_babel import gettext as __
from flask_babel import lazy_gettext as _
import datetime, time, json
import pysnooper
from myapp.utils.py.py_k8s import K8s
from myapp.utils.py.py_prometheus import Prometheus
from myapp.utils import tenant
from myapp import security_manager,db

conf = app.config
logger = logging.getLogger(__name__)


# G2-5 Pod 分布视图与资源分析：query_list 支持项目组/用户真实过滤；
# used_gpu 经 py_prometheus 查 DCGM per-pod 指标回填（查询失败显式降级文案，不静默 0）
_FILTER_COLS = ('project', 'resource_group', 'username')


def _parse_query_filters():
    """从请求参数解析 G2-5 过滤器（项目组/用户/资源组）。

    baseFormApi.api_list 调用 query_list 时 filters 恒为 None，过滤器从
    query string（如 ?project=team-a&username=user2）或 form_data.filters 取。
    """
    filters = {}
    form_data = request.args.get('form_data', '{}') or '{}'
    if form_data.strip():
        try:
            parsed = json.loads(form_data)
        except ValueError:
            parsed = {}
        for item in parsed.get('filters', []) or []:
            col = item.get('col', '')
            value = item.get('value', '')
            if col in _FILTER_COLS and value not in (None, ''):
                filters[col] = str(value)
    for col in _FILTER_COLS:
        value = request.args.get(col, '')
        if value:
            filters[col] = value
    return filters


def _apply_filters(lst, filters):
    """对 pod 行应用过滤：项目组/资源组命中即可，用户需精确匹配。"""
    project = filters.get('project')
    resource_group = filters.get('resource_group')
    username = filters.get('username')
    back = []
    for pod in lst:
        if project and pod.get('project') != project:
            continue
        if resource_group and pod.get('resource_group') != resource_group:
            continue
        if username and pod.get('username') != username:
            continue
        back.append(pod)
    return back


# 项目组×资源类型聚合：cpu/内存单元格是 `used/request` 串，取 request 段求和
def aggregate_rows(lst):
    grouped = {}
    for pod in lst:
        key = (pod.get('cluster', ''), pod.get('resource_group', 'unknown'))
        if key not in grouped:
            grouped[key] = {
                "cluster": key[0],
                "resource_group": key[1],
                "pod_count": 0,
                "cpu_req": 0.0,
                "mem_req": 0.0,
                "gpu_req": 0.0,
            }
        cell = grouped[key]
        cell["pod_count"] += 1
        cell["cpu_req"] += float(str(pod.get('cpu', '0/0')).split('/')[-1].split('(')[0] or '0')
        cell["mem_req"] += float(str(pod.get('memory', '0/0')).split('/')[-1].split('(')[0] or '0')
        cell["gpu_req"] += float(str(pod.get('gpu', '0')).split('(')[0] or '0')
    rows = list(grouped.values())
    for row in rows:
        for k in ("cpu_req", "mem_req", "gpu_req"):
            row[k] = round(row[k], 2)
    return rows


def backfill_used_gpu(rows):
    """经 DCGM per-pod 指标（DCGM_FI_DEV_GPU_UTIL，Grafana pod-info 同源）回填 used_gpu。

    rows 里的 pod_name 是原始 pod 名（非渲染单元格）；used_gpu 为百分比。
    查询失败=监控不可用，显式降级文案；禁止静默标 0（规则 8/11）。
    未申请 GPU 的 pod（request=0）无度量语义，used_gpu 置 '-'.
    """
    try:
        prometheus = Prometheus(conf.get('PROMETHEUS', 'prometheus-k8s.monitoring:9090'))
        metrics = prometheus.get_resource_metric() or {}
    except Exception as e:
        logger.error("used_gpu 回填失败（DCGM 查询异常: %s），used_gpu 置降级文案", type(e).__name__)
        for pod in rows:
            pod["used_gpu"] = _DEGRADED
        return
    for pod in rows:
        request_gpu = float(str(pod.get('gpu', '0')).split('(')[0] or '0')
        if request_gpu <= 0:
            pod["used_gpu"] = '-'
            continue
        used = metrics.get(pod.get('pod_name', '')) or {}
        gpu_ratio = used.get('gpu')
        if gpu_ratio is not None:
            # get_resource_metric 里 gpu 已是 0-1（util/100），换算成百分比
            pod["used_gpu"] = str(round(gpu_ratio * 100, 1))
        else:
            pod["used_gpu"] = _DEGRADED


_DEGRADED = '监控不可用'

# 机器学习首页资源弹窗
# @pysnooper.snoop()
def node_traffic():
    all_node_json = cache.get("total_resource_node_traffic_data")
    all_node_json = all_node_json if all_node_json else {}
    if not all_node_json:
        clusters = conf.get('CLUSTERS', {})
        for cluster_name in clusters:
            try:
                cluster = clusters[cluster_name]
                k8s_client = K8s(cluster.get('KUBECONFIG', ''))
                all_node = k8s_client.get_node(cache=True)
                all_node_resource = k8s_client.get_all_node_allocated_resources(cache=(len(all_node)>50))   # 这个非常耗时间
                all_node_json[cluster_name] = {}
                for node in all_node:
                    all_node_json[cluster_name][node['hostip']] = node
                    node_allocated_resources = all_node_resource.get(node['name'], {
                        "used_cpu": 0,
                        "used_memory": 0,
                        "used_gpu": 0
                    })
                    # print(node_allocated_resources)
                    all_node_json[cluster_name][node['hostip']].update(node_allocated_resources)
            except Exception as e:
                traceback.print_exc()

        cache.set("total_resource_node_traffic_data",all_node_json,timeout=10)

    # print(all_node_json)
    # 数据格式说明 dict:
    # 'delay': Integer 延时隐藏 单位: 毫秒 0为不隐藏
    # 'hit': Boolean 是否命中
    # 'target': String 当前目标
    # 'type': String 类型 目前仅支持html类型
    # 'title': String 标题
    # 'content': String 内容html内容
    # /static/appbuilder/mnt/make_pipeline.mp4
    message = ''
    td_html = '<td style="border: 1px solid black;padding: 10px">%s</th>'
    message += "<tr>%s %s %s %s %s %s %s<tr>" % (
        td_html % __("集群"), td_html % __("资源组"), td_html % __("机器"), td_html % __("机型"), td_html % __("cpu占用率"), td_html % __("内存占用率"),
        td_html % __("AI加速卡"))

    joined_cluster_org=[]
    global_cluster_load={}
    if not g.user.is_admin():
        joined_project = security_manager.get_join_projects(session=db.session)
        joined_cluster_org = list(set([project.cluster_name+"-"+project.org for project in joined_project]))

    for cluster_name in all_node_json:
        global_cluster_load[cluster_name] = {
            "cpu_req": 0,
            "cpu_all": 0,
            "mem_req": 0,
            "mem_all": 0,
            "gpu_req": 0,
            "gpu_all": 0
        }
        nodes = all_node_json[cluster_name]
        # nodes = sorted(nodes.items(), key=lambda item: item[1]['labels'].get('org','public'))
        # ips = [node[0] for node in nodes]
        # values = [node[1] for node in nodes]
        # nodes = dict(zip(ips,values))

        # 按项目组和设备类型分组
        stored_nodes = {}
        for ip in nodes:
            org = nodes[ip]['labels'].get('org', 'unknown')
            device = 'cpu'
            if nodes[ip]['labels'].get('gpu','')=='true':
                device = 'gpu/' + nodes[ip]['labels'].get('gpu-type', '')
            if org not in stored_nodes:
                stored_nodes[org] = {}
            if device not in stored_nodes[org]:
                stored_nodes[org][device] = {}
            stored_nodes[org][device][ip] = nodes[ip]
        nodes = {}
        for org in stored_nodes:
            for device in stored_nodes[org]:
                nodes.update(stored_nodes[org][device])

        cluster_config = conf.get('CLUSTERS', {}).get(cluster_name, {})
        grafana_url = "//" + cluster_config.get('HOST', request.host).split('|')[-1].strip() + conf.get('GRAFANA_CLUSTER_PATH')
        for ip in nodes:
            org = nodes[ip]['labels'].get('org', 'unknown')
            if g.user.is_admin():
                node_dashboard_url = "//" + cluster_config.get('HOST', request.host).split('|')[-1].strip() + conf.get('K8S_DASHBOARD_CLUSTER', '/k8s/dashboard/cluster/') + '#/node/%s?namespace=default' % nodes[ip]['name']
                ip_html = '<a target="_blank" href="%s">%s</a>' % (node_dashboard_url, ip if nodes[ip]['status']=='Ready' else f'<del>{ip}</del>')
            else:
                ip_html = ip if nodes[ip]['status']=='Ready' else f'<del>{ip}</del>'

            share = nodes[ip]['labels'].get('share', 'true')
            color = "#FFFFFF" if share == 'true' else '#F0F0F0'
            device = ''
            if nodes[ip]['labels'].get('cpu','') == 'true':
                device = 'cpu/'
            if nodes[ip]['labels'].get('gpu','')=='true':
                device = device+'gpu/'
            device = device + nodes[ip]['labels'].get('gpu-type', '')
            device = device.strip('/')

            gpu_total = nodes[ip].get('gpu', 0)
            gpu_used = round(float(nodes[ip].get('used_gpu', 0)), 2)

            # 限制如果不是自己加入的资源组，则不显示
            if joined_cluster_org:
                if (cluster_name+"-"+org) not in joined_cluster_org:
                    continue

            message += '<tr bgcolor="%s">%s %s %s %s %s %s %s<tr>' % (
                color,
                td_html % cluster_name,
                td_html % org,
                td_html % ip_html,
                td_html % ('<a target="blank" href="%s">%s</a>' % (grafana_url, device)),
                td_html % ("cpu:%s/%s" % (nodes[ip]['used_cpu'], nodes[ip]['cpu'])),
                td_html % ("mem:%s/%s" % (nodes[ip]['used_memory'], nodes[ip]['memory'])),
                td_html % (f"gpu:{gpu_used}/{round(float(gpu_total))}"),

                # td_html % (','.join(list(set(nodes[ip]['user']))[0:1]))
            )

            global_cluster_load[cluster_name]['cpu_req'] += round(float(nodes[ip]['used_cpu']))
            global_cluster_load[cluster_name]['cpu_all'] += round(float(nodes[ip]['cpu']))
            global_cluster_load[cluster_name]['mem_req'] += round(float(nodes[ip]['used_memory']))
            global_cluster_load[cluster_name]['mem_all'] += round(float(nodes[ip]['memory']))
            global_cluster_load[cluster_name]['gpu_req'] += round(float(gpu_used), 2)
            global_cluster_load[cluster_name]['gpu_all'] += round(float(gpu_total))

    message = Markup('<div style="padding:20px"><table>%s</table></div>' % message)
    # 集群整体利用率的数据保持60s才过期
    cache.set('total_resource_global_cluster_load',global_cluster_load,timeout=60)

    data = {
        'content': message,
        'delay': 300000,
        'hit': True,
        'target': conf.get('MODEL_URLS', {}).get('total_resource', ''),
        'title': __('机器负载'),
        'style': {
            'height': '600px'
        },
        'type': 'html',
    }
    # 返回模板
    return data


# pipeline每个任务的资源占用情况
# @pysnooper.snoop()
def pod_resource():
    all_tasks_json = cache.get("total_resource_pod_resource_data")
    all_tasks_json = all_tasks_json if all_tasks_json else {}

    if not all_tasks_json:
        clusters = conf.get('CLUSTERS', {})
        for cluster_name in clusters:
            cluster = clusters[cluster_name]
            try:
                # 获取pod的资源占用
                all_tasks_json[cluster_name] = {}
                # print(all_node_json)
                all_namespaces = security_manager.get_all_namespace(db.session)
                all_namespaces.append('aihub')
                all_namespaces=list(set(all_namespaces))
                def get_namespace_task(namespace):
                    k8s_client = K8s(cluster.get('KUBECONFIG', ''))
                    result={}
                    all_pods = k8s_client.get_pods(namespace=namespace,cache=True)
                    for pod in all_pods:
                        org = pod['node_selector'].get("org", 'unknown')
                        if org not in result:
                            result[org] = {}
                        if k8s_client.exist_hold_resource(pod):
                            user = pod['labels'].get('user', pod['labels'].get('username', pod['labels'].get('run-rtx', pod['labels'].get('rtx-user','admin'))))
                            if user:
                                request_gpu = int(pod.get('gpu', 0))

                                result[org][pod['name']] = {}
                                result[org][pod['name']]['username'] = user
                                result[org][pod['name']]['host_ip'] = pod['host_ip']
                                result[org][pod['name']]['pod_ip'] = pod['pod_ip']
                                # print(namespace,pod)
                                result[org][pod['name']]['request_memory'] = pod['memory']
                                result[org][pod['name']]['request_cpu'] = pod['cpu']
                                result[org][pod['name']]['limit_memory'] = pod['limit_memory']
                                result[org][pod['name']]['limit_cpu'] = pod['limit_cpu']
                                result[org][pod['name']]['request_gpu'] = request_gpu
                                result[org][pod['name']]['used_memory'] = '0'
                                result[org][pod['name']]['used_cpu'] = '0'
                                result[org][pod['name']]['used_gpu'] = '0'
                                result[org][pod['name']]['label'] = pod['labels']
                                result[org][pod['name']]['annotations'] = pod['annotations']

                                result[org][pod['name']]['start_time'] = pod['start_time'].strftime('%Y-%m-%d %H:%M:%S')
                                # print(namespace,org,pod['name'])

                    # 获取pod的资源使用
                    all_pods_metrics = k8s_client.get_pod_metrics(namespace=namespace)
                    # print(all_pods_metrics)
                    for pod in all_pods_metrics:
                        for org in result:
                            if pod['name'] in result[org]:
                                result[org][pod['name']]['used_memory'] = pod['memory']
                                result[org][pod['name']]['used_cpu'] = pod['cpu']
                                # print(namespace,org,pod['name'])
                                break
                    return result

                for namespace in all_namespaces:
                    all_tasks_json[cluster_name][namespace] = get_namespace_task(namespace=namespace)

                    # print(all_tasks_json)
            except Exception as e:
                traceback.print_exc()

        cache.set("total_resource_pod_resource_data",all_tasks_json,timeout=10)


    all_pod_resource = []
    for cluster_name in all_tasks_json:
        cluster_config = conf.get('CLUSTERS', {}).get(cluster_name, {})
        for namespace in all_tasks_json[cluster_name]:
            for org in all_tasks_json[cluster_name][namespace]:
                for pod_name in all_tasks_json[cluster_name][namespace][org]:
                    pod = all_tasks_json[cluster_name][namespace][org][pod_name]
                    dashboard_url = f'/k8s/web/search/{cluster_name}/{namespace}/{pod_name}'
                    task_grafana_url = "//" + cluster_config.get('HOST', request.host).split('|')[-1].strip() + conf.get('GRAFANA_TASK_PATH')
                    node_grafana_url = "//" + cluster_config.get('HOST', request.host).split('|')[-1].strip() + conf.get('GRAFANA_NODE_PATH')
                    pod_resource={
                        "cluster":cluster_name,
                        'project':pod['annotations'].get('project','unknown'),
                        "resource_group":org,
                        "namespace":Markup('<a target="blank" href="%s">%s</a>' % (dashboard_url, namespace)),
                        "pod":Markup('<a target="blank" href="%s">%s</a>' % (task_grafana_url + pod_name, pod_name)),
                        "pod_info":f"{cluster_name}:{namespace}:{org}:{pod_name}",
                        "pod_name":pod_name,
                        "label":pod['label'],
                        "username":pod['username'],
                        "node":Markup('<a target="blank" href="%s">%s</a>' % (node_grafana_url + pod.get("host_ip",""), pod.get("host_ip",""))),
                        "cpu":"%s/%s" % (math.ceil(round(float(pod.get('used_cpu', '0'))) / 1000), round(float(pod.get('request_cpu', '0'))) or round(float(pod.get('limit_cpu', '0')))),
                        "memory":"%s/%s" % (round(float(pod.get('used_memory', '0'))), round(float(pod.get('request_memory', '0'))) or round(float(pod.get('limit_memory', '0')))),
                        "gpu":"%s" % str(round(float(pod.get('request_gpu', '0')),2)),
                        "used_gpu": '0',
                        "start_time":pod['start_time']
                    }
                    all_pod_resource.append(pod_resource)
    backfill_used_gpu(all_pod_resource)
    return all_pod_resource


# G3-5 任务统计（04-管理.md G3-5，DOC-27 收窄为任务统计）：
# 成功率/队列中数/耗时分布从 workflow 运行实例（status/status_more 的 phase、startedAt/finishedAt）
# 取数，cross pipeline 标签订位归属；数据与 workflow/pipeline 表可对账。不做独立大屏/widget 编排引擎。
_RUNNING_PHASES = ('Pending', 'Running', 'Suspended')
_FAILED_PHASES = ('Failed', 'Error')
_SUCCEED_PHASE = 'Succeeded'
# 耗时分布桶（小时）：<1h / 1-6h / 6-24h / >24h
_DURATION_BUCKETS = ((0, 1, '<1h'), (1, 6, '1-6h'), (6, 24, '6-24h'), (24, None, '>24h'))


def _workflow_phase(workflow):
    """运行实例状态：优先 status_more.phase（k8s argo phase），否则 status 列。"""
    if workflow.status_more:
        try:
            phase = json.loads(workflow.status_more).get('phase', '')
        except ValueError:
            phase = ''
        if phase:
            return str(phase)
    return workflow.status or ''


def _parse_dt(text):
    """解析 argo 时间戳（'2026-12-27T10:00:00Z' 或 '2026-12-27 10:00:00'），失败返回 None。"""
    if not text:
        return None
    text = str(text).rstrip('Z')
    for fmt in ('%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _workflow_elapsed_hours(workflow):
    """终止态实例耗时(小时)：finishedAt - startedAt；缺时间戳返回 None（不计入分布）。"""
    try:
        status_more = json.loads(workflow.status_more) if workflow.status_more else {}
    except ValueError:
        status_more = {}
    if not isinstance(status_more, dict):
        return None
    start = _parse_dt(status_more.get('startedAt', ''))
    finish = _parse_dt(status_more.get('finishedAt', ''))
    if not start or not finish:
        return None
    return max((finish - start).total_seconds(), 0) / 3600.0


def _workflow_pipeline_id(workflow):
    """workflow 归属 pipeline：labels.pipeline-id。"""
    try:
        labels = json.loads(workflow.labels) if workflow.labels else {}
    except ValueError:
        labels = {}
    return labels.get('pipeline-id', '')


def task_stats(scope_user=None):
    """聚合 workflow 运行实例的任务统计。

    scope_user: 非 admin 传当前用户名（只统计本人实例）；None=全量。
    返回 total/succeeded/failed/running(队列中)/success_rate/duration_histogram/per_pipeline。
    """
    from myapp.models.model_job import Workflow, Pipeline
    query = db.session.query(Workflow)
    if scope_user is not None:
        query = query.filter(Workflow.username == scope_user)
    workflows = query.all()

    phase_count = {_SUCCEED_PHASE: 0, 'Failed': 0, 'Error': 0, 'Running': 0,
                   'Pending': 0, 'Suspended': 0, 'Unknown': 0}
    duration_buckets = [0] * len(_DURATION_BUCKETS)
    per_pipeline = {}
    for wf in workflows:
        phase = _workflow_phase(wf)
        phase = phase if phase in phase_count else 'Unknown'
        phase_count[phase] += 1
        pid = _workflow_pipeline_id(wf)
        if pid:
            cell = per_pipeline.setdefault(pid, {_SUCCEED_PHASE: 0, 'Failed': 0, 'queue': 0, 'total': 0})
            cell['total'] += 1
            if phase == _SUCCEED_PHASE:
                cell[_SUCCEED_PHASE] += 1
            elif phase in _FAILED_PHASES:
                cell['Failed'] += 1
            elif phase in _RUNNING_PHASES:
                cell['queue'] += 1
        # 耗时分布：只统计终止态（运行中耗时不稳定）
        if phase == _SUCCEED_PHASE or phase in _FAILED_PHASES:
            hours = _workflow_elapsed_hours(wf)
            if hours is not None:
                for i, (_lo, hi, _lbl) in enumerate(_DURATION_BUCKETS):
                    if hi is None or hours < hi:
                        duration_buckets[i] += 1
                        break

    terminal = phase_count[_SUCCEED_PHASE] + phase_count['Failed'] + phase_count['Error']
    success_rate = round(phase_count[_SUCCEED_PHASE] / terminal * 100, 1) if terminal else 0.0
    queue = phase_count['Running'] + phase_count['Pending'] + phase_count['Suspended']
    histogram = [{'label': lbl, 'count': duration_buckets[i]}
                 for i, (_l, _h, lbl) in enumerate(_DURATION_BUCKETS)]
    return {
        'total': len(workflows),
        'succeeded': phase_count[_SUCCEED_PHASE],
        'failed': phase_count['Failed'] + phase_count['Error'],
        'running': queue,
        'success_rate': success_rate,
        'duration_histogram': histogram,
        'per_pipeline': per_pipeline,
    }


def task_stats_echart_parts(stats):
    """任务统计区块的 echart 片段（JS 字面量串）：供整体资源页 echart_option 合并 / 独立区块装配。"""
    histogram = stats['duration_histogram'] or []
    labels = json.dumps([h['label'] for h in histogram])
    counts = json.dumps([h['count'] for h in histogram])
    success_rate = stats['success_rate']
    title = '''
            {
                "subtext": '任务统计',
                "left": '50%',
                "top": '45%',
                "textAlign": 'center'
            }'''
    grid = '''
        {
            "left": '8%',
            "top": '58%',
            "width": '38%',
            "height": '26%'
        }'''
    xaxis = '''
        {
            "type": 'category',
            "gridIndex": 0,
            "data": %s
        }''' % labels
    yaxis = '''
        {
            "type": 'value',
            "gridIndex": 0,
            "name": '实例数'
        }'''
    series = '''
        {
            "name": '耗时分布',
            "type": 'bar',
            "xAxisIndex": 0,
            "yAxisIndex": 0,
            "data": %s,
            "label": { "show": true, "position": "top" }
        },
        {
            "name": '成功率',
            "type": 'pie',
            "radius": ['40%%', '66%%'],
            "center": ['76%%', '72%%'],
            "label": { "show": true, "formatter": '{b}: {c}%%' },
            "data": [
                { "name": "成功", "value": %s },
                { "name": "失败", "value": %s }
            ]
        }''' % (counts, success_rate, round(100 - success_rate, 1))
    return {"title": title, "grid": grid, "xaxis": xaxis, "yaxis": yaxis, "series": series}


def task_stats_echart(stats):
    """任务统计独立区块 option（/task_stats 端点返回；前端 eval 渲染需 JS 字面量）。"""
    parts = task_stats_echart_parts(stats)
    return '''
{
    "title": [%s],
    "grid": [%s],
    "xAxis": [%s],
    "yAxis": [%s],
    "series": [%s]
}
''' % (parts['title'], parts['grid'], parts['xaxis'], parts['yaxis'], parts['series'])


# 添加api
class Total_Resource_ModelView_Api(MyappFormRestApi):
    route_base = '/total_resource/api'
    order_columns = ["cpu", "memory", "start_time"]
    primary_key = 'pod_info'
    cols_width = {
        "cluster": {"type": "ellip2", "width": 80},
        "resource_group": {"type": "ellip2", "width": 80},
        "project": {"type": "ellip2", "width": 100},
        "namespace": {"type": "ellip2", "width": 100},
        "node": {"type": "ellip2", "width": 130},
        "pod": {"type": "ellip2", "width": 300},
        "username": {"type": "ellip2", "width": 100},
        "cpu": {"type": "ellip2", "width": 70},
        "memory": {"type": "ellip2", "width": 70},
        "gpu": {"type": "ellip2", "width": 70},
        "start_time":{"type": "ellip2", "width": 200},
    }
    label_columns = {
        "cluster": _("集群"),
        "project": _("项目组"),
        "resource_group": _("资源组"),
        "namespace": _("类型"),
        "label": _("标签"),
        "pod": _("容器(资源使用)"),
        "username": _("用户"),
        "node": _("节点(资源使用)"),
        "cpu": _("cpu"),
        "memory": _("内存"),
        "gpu": _("AI卡"),
        "used_gpu": _("GPU使用率%"),
        "start_time":_("创建时间")
    }
    ops_link = [
        {
            "text": _("gpu资源监控"),
            "url": conf.get('GRAFANA_GPU_PATH')
        },
        {
            "text": _("集群负载"),
            "url": conf.get('GRAFANA_CLUSTER_PATH')
        }
    ]
    label_title = _('整体资源')
    list_title = _("运行中资源列表")
    page_size = 1000
    enable_echart = True
    base_permissions = ['can_list']
    list_columns = ['cluster','project', 'resource_group', 'namespace', 'pod', 'username', 'node', 'cpu', 'memory', 'gpu', 'used_gpu', 'start_time']

    alert_config = {
        conf.get('MODEL_URLS', {}).get('total_resource', ''): node_traffic
    }

    def query_list(self, order_column, order_direction, page_index, page_size, filters=None, **kargs):
        # G2-5：filters 支持项目组/用户真实过滤；非 admin 先限本人再按参数收窄
        lst = pod_resource()

        if filters is None:
            filters = _parse_query_filters()

        # 非管理员只查看自己的
        if not g.user.is_admin():
            lst = [pod for pod in lst if pod['username']==g.user.username]

        # 多租户：租户管理员只看本租户用户的资源（开关关/系统管理员不变）
        lst = tenant.filter_rows(lst, g.user)

        # 管理员按参数真实过滤；非管理员参数进一步收窄（与本人的交集）
        if filters:
            lst = _apply_filters(lst, filters)

        if order_column and lst:
            if order_column in ['cpu','memory']:
                lst = sorted(lst, key=lambda d:float(d[order_column].split('/')[0])/float(d[order_column].split('/')[1]) if '/0' not in d[order_column] else 0, reverse = False if order_direction=='asc' else True)
            elif order_column in ['start_time']:
                lst = sorted(lst, key=lambda d: d[order_column],reverse=False if order_direction == 'asc' else True)
        total_count=len(lst)
        return total_count,lst

    # G2-5 项目组×资源类型聚合视图（数据契约；整体资源页 echart 同源渲染）
    @expose_api(description="项目组×资源类型聚合", url="/aggregate", methods=["GET"])
    def aggregate(self):
        user = g.user if has_request_context() else None
        rows = aggregate_rows(tenant.filter_rows(pod_resource(), user))
        option = self._aggregate_echart(rows)
        return {
            "status": 0,
            "message": "success",
            "result": {
                "rows": rows,
                "echart_option": option,
            }
        }

    # G3-5 任务统计：成功率/队列中/耗时分布（数据源 workflow 实例状态，对账 pipeline 表）。
    # 非 admin 只统计本人实例；admin 全量。
    @expose_api(description="任务统计", url="/task_stats", methods=["GET"])
    def task_stats(self):
        user = getattr(g, 'user', None)
        scope_user = None if (user is None or (hasattr(user, 'is_admin') and user.is_admin())) \
            else getattr(user, 'username', None)
        stats = task_stats(scope_user=scope_user)
        return {
            "status": 0,
            "message": "success",
            "result": {
                **stats,
                "echart_option": task_stats_echart(stats),
            }
        }

    def _aggregate_echart(self, rows):
        orgs = [r["resource_group"] for r in rows]
        data = {
            "title": {"text": '项目组×资源类型聚合', "left": 'center'},
            "tooltip": {"trigger": "axis"},
            "legend": {"data": ["CPU请求(核)", "内存请求(GB)", "GPU请求(卡)"], "bottom": 0},
            "grid": {"left": 40, "right": 20, "bottom": 40, "top": 40},
            "xAxis": {"type": "category", "data": orgs},
            "yAxis": {"type": "value"},
            "series": [
                {"name": "CPU请求(核)", "type": "bar", "data": [r["cpu_req"] for r in rows]},
                {"name": "内存请求(GB)", "type": "bar", "data": [r["mem_req"] for r in rows]},
                {"name": "GPU请求(卡)", "type": "bar", "data": [r["gpu_req"] for r in rows]},
            ],
        }
        return json.dumps(data, ensure_ascii=False)


    # @pysnooper.snoop()
    def echart_option(self, filters=None):
        global_cluster_load = cache.get('total_resource_global_cluster_load')
        if not global_cluster_load:
            node_traffic()
            global_cluster_load = cache.get('total_resource_global_cluster_load')

        from myapp.utils.py.py_prometheus import Prometheus
        prometheus = Prometheus(conf.get('PROMETHEUS', 'prometheus-k8s.monitoring:9090'))
        # prometheus = Prometheus('9.135.92.226:15046')
        pod_resource_metric = cache.get('total_resource_pod_resource_metric')
        if not pod_resource_metric:
            pod_resource_metric = prometheus.get_resource_metric()
            cache.set('total_resource_pod_resource_metric', pod_resource_metric,timeout=60)


        all_resource={
            "mem_all": sum([round(float(global_cluster_load[cluster_name]['mem_all'])) for cluster_name in global_cluster_load]),
            "cpu_all": sum([round(float(global_cluster_load[cluster_name]['cpu_all'])) for cluster_name in global_cluster_load]),
            "gpu_all": sum([round(float(global_cluster_load[cluster_name]['gpu_all'])) for cluster_name in global_cluster_load]),
        }
        all_resource_req = {
            "mem_req": sum([round(float(global_cluster_load[cluster_name]['mem_req'])) for cluster_name in global_cluster_load]),
            "cpu_req": sum([round(float(global_cluster_load[cluster_name]['cpu_req'])) for cluster_name in global_cluster_load]),
            "gpu_req": sum([round(float(global_cluster_load[cluster_name]['gpu_req'])) for cluster_name in global_cluster_load]),
        }
        all_resource_used = {
            "mem_used": sum([pod_resource_metric[x].get('memory',0) for x in pod_resource_metric]),
            "cpu_used": sum([pod_resource_metric[x].get('cpu',0) for x in pod_resource_metric]),
            "gpu_used": sum([pod_resource_metric[x].get('gpu',0) for x in pod_resource_metric]),
        }

        resource_options = open('myapp/utils/echart/resource.txt').read()
        chat1 = copy.deepcopy(resource_options)
        chat1 = chat1.replace('MEM_NAME', __('内存总量(G)')).replace('MEM_CENTER_X', '7%').replace('MEM_VALUE', str(round(float(all_resource['mem_all']))))
        chat1 = chat1.replace('CPU_NAME', __('CPU总量(核)')).replace('CPU_CENTER_X', '17%').replace('CPU_VALUE', str(round(float(all_resource['cpu_all']))))
        chat1 = chat1.replace('GPU_NAME', __('GPU总量(卡)')).replace('GPU_CENTER_X', '27%').replace('GPU_VALUE', str(round(float(all_resource['gpu_all']))))
        chat1 = chat1.replace('MEM_MAX', str(round(all_resource['mem_all']*2))).replace('CPU_MAX', str(round(float(all_resource['cpu_all'])*2))).replace('GPU_MAX', str(round(float(all_resource['gpu_all'])*2)))
        chat1 = chat1.strip('\n').strip(' ').strip(',')

        chat2 = copy.deepcopy(resource_options)
        chat2 = chat2.replace('MEM_NAME',__('内存占用率')).replace('MEM_CENTER_X','40%').replace('MEM_VALUE',str(round(100*all_resource_req['mem_req']/(0.001+all_resource['mem_all']))))
        chat2 = chat2.replace('CPU_NAME',__('CPU占用率')).replace('CPU_CENTER_X','50%').replace('CPU_VALUE',str(round(100*all_resource_req['cpu_req']/(0.001+all_resource['cpu_all']))))
        chat2 = chat2.replace('GPU_NAME',__('GPU占用率')).replace('GPU_CENTER_X','60%').replace('GPU_VALUE',str(round(100*all_resource_req['gpu_req']/(0.001+all_resource['gpu_all']))))
        chat2 = chat2.replace('MEM_MAX', '100').replace('CPU_MAX', '100').replace('GPU_MAX', '100').replace('{a|{value}}','{a|{value}%}')
        chat2 = chat2.strip('\n').strip(' ').strip(',')

        chat3 = copy.deepcopy(resource_options)
        chat3 = chat3.replace('MEM_NAME',__('内存利用率')).replace('MEM_CENTER_X','73%').replace('MEM_VALUE',str(min(100,round(100*all_resource_used['mem_used']/(0.001+all_resource['mem_all'])))))
        chat3 = chat3.replace('CPU_NAME',__('CPU利用率')).replace('CPU_CENTER_X','83%').replace('CPU_VALUE',str(min(100,round(100*all_resource_used['cpu_used']/(0.001+all_resource['cpu_all'])))))
        chat3 = chat3.replace('GPU_NAME',__('GPU利用率')).replace('GPU_CENTER_X','93%').replace('GPU_VALUE',str(min(100,round(100*all_resource_used['gpu_used']/(0.001+all_resource['gpu_all'])))))
        chat3 = chat3.replace('MEM_MAX', '100').replace('CPU_MAX', '100').replace('GPU_MAX', '100').replace('{a|{value}}','{a|{value}%}')
        chat3 = chat3.strip('\n').strip(' ').strip(',')
        DATA = ',\n'.join([chat1,chat2,chat3])
        # G3-5 任务统计区块：成功率环形图 + 耗时分布柱状图，追加到整体资源页 echart canvas
        task_parts = task_stats_echart_parts(task_stats())
        option = '''
        {
            "title": [
                {
                    "subtext": '集群信息',
                    "left": '17%',
                    "top": '75%',
                    "textAlign": 'center'
                },
                {
                    "subtext": '资源占用率',
                    "left": '50%',
                    "top": '75%',
                    "textAlign": 'center'
                },
                {
                    "subtext": '资源利用率',
                    "left": '83%',
                    "top": '75%',
                    "textAlign": 'center'
                },
                TASK_TITLE
            ],
            "grid": [TASK_GRID],
            "xAxis": [TASK_XAXIS],
            "yAxis": [TASK_YAXIS],
            "series": [
                DATA,
                TASK_SERIES
            ]
        }

        '''
        option=option.replace('DATA',DATA)
        option = option.replace('TASK_TITLE', task_parts['title'])
        option = option.replace('TASK_GRID', task_parts['grid'])
        option = option.replace('TASK_XAXIS', task_parts['xaxis'])
        option = option.replace('TASK_YAXIS', task_parts['yaxis'])
        option = option.replace('TASK_SERIES', task_parts['series'])
        option = option.replace('集群信息',__('集群信息')).replace('资源占用率',__('资源占用率')).replace('资源利用率',__('资源利用率'))

        return option

    message = '如果是pipeline命名空间，按照run-id进行删除。\n如果是jupyter命名空间，直接删除pod\n'
    @action("muldelete", "清理", "清理选中的pipeline，service，notebook的pod，但并不删除他们?", "fa-trash", single=False)
    # @pysnooper.snoop()
    @event_logger.log_this
    def muldelete(self, items):
        pod_resource()
        all_task_resource = cache.get("total_resource_pod_resource_data")
        all_task_resource = all_task_resource if all_task_resource else {}
        clusters = conf.get('CLUSTERS', {})
        for item in items:
            try:
                cluster_name,namespace,org,pod_name = item.split(":")
                cluster = clusters[cluster_name]
                print(cluster_name,namespace,pod_name)
                k8s_client = K8s(cluster.get('KUBECONFIG', ''))
                pod = all_task_resource[cluster_name][namespace][org][pod_name]
                # 如果是jupyter命名空间，直接删除pod
                if namespace=='jupyter':
                    k8s_client.delete_pods(namespace=namespace,pod_name=pod_name)
                    k8s_client.delete_service(namespace=namespace,name=pod_name)
                    service_external_name = (pod_name + "-external").lower()[:60].strip('-')
                    k8s_client.delete_service(namespace=namespace, name=service_external_name)
                    k8s_client.delete_istio_ingress(namespace=namespace, name=pod_name)
                # 如果是service命名空间，需要删除deployment和service和虚拟服务
                if namespace=='service':
                    service_name = pod['label'].get("app",'')
                    if service_name:
                        service_external_name = (service_name + "-external").lower()[:60].strip('-')
                        k8s_client.delete_deployment(namespace=namespace, name=service_name)
                        k8s_client.delete_service(namespace=namespace, name=service_name)
                        k8s_client.delete_service(namespace=namespace, name=service_external_name)
                        k8s_client.delete_istio_ingress(namespace=namespace, name=service_name)
                        k8s_client.delete_crd(group='batch.volcano.sh', version='v1alpha1', plural='jobs', namespace=namespace, name=service_name + "-vc")
                        k8s_client.delete_pods(namespace=namespace, pod_name=pod_name)
                        # 把推理服务的状态改为offline
                    pod_type = pod['label'].get("pod-type",'')
                    if pod_type=='inference':
                        from myapp.models.model_serving import InferenceService
                        inference = db.session.query(InferenceService).filter_by(name=service_name).first()
                        if inference:
                            inference.model_status='offline'
                            db.session.commit()
                # 如果是aihub命名空间，需要删除 deployemnt和service和虚拟服务
                if namespace == 'aihub':
                    service_name = pod['label'].get("app", '')
                    if service_name:
                        k8s_client.delete_deployment(namespace=namespace, name=service_name)
                        k8s_client.delete_service(namespace=namespace, name=service_name)
                        k8s_client.delete_istio_ingress(namespace=namespace, name=service_name)
                    from myapp.models.model_aihub import Aihub
                    aihub = db.session.query(Aihub).filter_by(name=service_name).first()
                    if aihub:
                        expand = json.loads(aihub.expand) if aihub.expand else {}
                        expand['status'] = 'offline'
                        aihub.expand = json.dumps(expand)
                        db.session.commit()
                # 如果是pipeline命名空间，按照run-id进行删除，这里先只删除pod，也会造成任务停止
                if namespace == 'pipeline':
                    k8s_client.delete_pods(namespace=namespace, pod_name=pod_name)
                    run_id = pod['label'].get("run-id", '')
                    if run_id:
                        k8s_client.delete_workflow(all_crd_info=conf.get("CRD_INFO", {}),namespace='pipeline',run_id=run_id)

                if namespace == 'automl':
                    vcjob_name = pod['label'].get("app", '')
                    k8s_client.delete_pods(namespace=namespace, pod_name=pod_name)
                    if vcjob_name:
                        k8s_client.delete_volcano(namespace=namespace, name=vcjob_name)
                        k8s_client.delete_service(namespace=namespace,labels={'app':vcjob_name})
                        k8s_client.delete_istio_ingress(namespace=namespace,name=pod_name)
                    from myapp.models.model_nni import NNI
                    nni = db.session.query(NNI).filter_by(name=vcjob_name).first()
                    if nni:
                        expand = json.loads(nni.expand) if nni.expand else {}
                        expand['status'] = 'offline'
                        nni.expand = json.dumps(expand)
                        db.session.commit()
            except Exception as e:
                print(e)

        return json.dumps(
            {
                "message": 'delete: '+str(items),
            }, indent=4, ensure_ascii=False
        )

    # # @pysnooper.snoop()
    # def add_more_info(self, response, **kwargs):
    #     if not g.user or not g.user.is_admin():
    #         response['action'] = {}


    @expose_api(description="暴露监控数据",url="/data", methods=["GET"])
    def data(self):
        global_cluster_load = cache.get('total_resource_global_cluster_load')
        all_node_json = cache.get("total_resource_node_traffic_data")
        all_task_resource = cache.get("total_resource_pod_resource_data")
        if not global_cluster_load or not all_node_json:
            node_traffic()
            global_cluster_load = cache.get('total_resource_global_cluster_load')
            all_node_json = cache.get("total_resource_node_traffic_data")
        if not all_task_resource:
            pod_resource()
            all_task_resource = cache.get("total_resource_pod_resource_data")

        return {
            "status": 0,
            "message": "success",
            "result":{
                "pods":all_task_resource,
                "nodes":all_node_json,
                "cluster":global_cluster_load,
            }
        }


appbuilder.add_api(Total_Resource_ModelView_Api)

