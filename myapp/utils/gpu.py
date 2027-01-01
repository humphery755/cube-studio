"""国产算力与 vGPU（WP-I）：0 卡可见性隔离环境变量、小数卡（vGPU）资源转换。

规格：官方文档「vGPU虚拟化.md」平台侧调度机制表 +「国产算力接入全流程SOP.md」GPU_NONE。
"""

# 申请 0 卡时注入的可见设备变量（防止 GPU 镜像看到并占用节点全部卡）
GPU_NONE_ENV = (
    ('NVIDIA_VISIBLE_DEVICES', 'none'),
    ('HIP_VISIBLE_DEVICES', '-1'),
    ('ASCEND_VISIBLE_DEVICES', 'void'),
)


def vgpu_resource_name():
    """VGPU_RESOURCE 支持字符串或 {驱动类型: 资源名} 字典，返回当前驱动类型对应资源名。"""
    from myapp import conf
    resource = conf.get('VGPU_RESOURCE', '') or ''
    if isinstance(resource, dict):
        drive_type = (conf.get('VGPU_DRIVE_TYPE', '') or 'vgpu').strip()
        return resource.get(drive_type, '') or ''
    return resource


def is_fractional_gpu(gpu_num):
    try:
        return 0 < float(gpu_num) < 1
    except (TypeError, ValueError):
        return False


def fractional_gpu_requests(gpu_num):
    """小数卡（0<gpu_num<1）的容器资源请求；整卡与 0 卡返回 {}。

    vgpu（HAMi）→ nvidia.com/gpumem-percentage + nvidia.com/gpucores（N×100）；
    mgpu（腾讯 vcuda）→ 走 pod 注解，不占容器资源；
    其他自定义驱动 → VGPU_RESOURCE 资源名申请 N×10。
    """
    from myapp import conf
    if not is_fractional_gpu(gpu_num):
        return {}
    drive_type = (conf.get('VGPU_DRIVE_TYPE', '') or 'vgpu').strip()
    percent = str(int(round(float(gpu_num) * 100)))
    if drive_type == 'vgpu':
        return {'nvidia.com/gpumem-percentage': percent, 'nvidia.com/gpucores': percent}
    if drive_type == 'mgpu':
        return {}
    name = vgpu_resource_name()
    if not name:
        raise ValueError('小数卡 GPU 申请需要配置 VGPU_DRIVE_TYPE（vgpu/mgpu）或 VGPU_RESOURCE')
    return {name: str(float(gpu_num) * 10)}


def fractional_pod_annotations(gpu_num):
    """小数卡在 pod 级需要的注解（mgpu 的 vcuda-core-limit）。"""
    from myapp import conf
    if not is_fractional_gpu(gpu_num):
        return {}
    if (conf.get('VGPU_DRIVE_TYPE', '') or 'vgpu').strip() == 'mgpu':
        return {'tencent.com/vcuda-core-limit': str(int(round(float(gpu_num) * 100)))}
    return {}


def cluster_type(cluster_name):
    """集群类型：standard（默认）/ edge（边缘，KubeEdge）/ serverless（虚拟节点）。"""
    from myapp import conf
    cluster = (conf.get('CLUSTERS', {}) or {}).get(cluster_name) or {}
    return (cluster.get('CLUSTER_TYPE', '') or 'standard').strip().lower()


def serverless_pod_overrides(cluster_name):
    """serverless 集群的 pod 适配：污点容忍与注解（由 SERVERLESS_TOLERATIONS/SERVERLESS_ANNOTATIONS 配置）。"""
    from myapp import conf
    if cluster_type(cluster_name) != 'serverless':
        return [], {}
    tolerations = []
    for item in conf.get('SERVERLESS_TOLERATIONS', []) or []:
        tolerations.append({
            'key': item.get('key', ''),
            'operator': item.get('operator', 'Exists'),
            'value': item.get('value', ''),
            'effect': item.get('effect', 'NoSchedule'),
        })
    return tolerations, dict(conf.get('SERVERLESS_ANNOTATIONS', {}) or {})
