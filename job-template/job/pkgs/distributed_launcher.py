# -*- coding: utf-8 -*-
"""分布式框架算子共用 launcher 胶水。

只负责三件事：
1. 读取平台注入的环境变量（资源/节点/卷/标签）；
2. 纯函数组装分布式 CRD（Volcano Job / Kubeflow PyTorchJob / MPIJob）；
3. 提交 CRD、stern 汇聚日志、轮询状态并返回退出码。

真正的分布式训练/通信全部交给各开源框架本体与 K8s operator。
本模块顶层只依赖标准库，kubernetes 客户端与 K8s 封装在运行时才导入，
便于单测直接 import 纯构造函数。
"""
import copy
import datetime
import json
import os
import re
import shlex
import subprocess
import threading
import time
import uuid

VOLCANO_CRD_INFO = {
    "group": "batch.volcano.sh",
    "version": "v1alpha1",
    "kind": "Job",
    "plural": "jobs",
    "timeout": 60 * 60 * 24 * 2,
}
PYTORCH_CRD_INFO = {
    "group": "kubeflow.org",
    "version": "v1",
    "kind": "PyTorchJob",
    "plural": "pytorchjobs",
    "timeout": 60 * 60 * 24 * 2,
}
MPI_CRD_INFO = {
    "group": "kubeflow.org",
    "version": "v1",
    "kind": "MPIJob",
    "plural": "mpijobs",
    "timeout": 60 * 60 * 24 * 2,
}
VOLCANO_SUCCESS_STATUSES = {"Completed"}
KUBEFLOW_SUCCESS_STATUSES = {"Succeeded"}
FAILED_STATUSES = {"Failed", "Aborted", "Terminated", "Error"}

# 与 py_k8s.K8s 的异构资源别名保持一致
GPU_RESOURCE_MAP = {
    "gpu": "nvidia.com/gpu",
    "vgpu": "nvidia.com/vgpu",
}


def parse_node_selector(raw):
    """解析 KFJ_TASK_NODE_SELECTOR（逗号/分号/换行/制表符分隔的 k=v）。"""
    selector = {}
    for item in re.split(r',|;|\n|\t', raw or ''):
        item = item.strip()
        if not item or '=' not in item:
            continue
        key, value = item.split('=', 1)
        key, value = key.strip(), value.strip()
        if key:
            selector[key] = value
    return selector


def parse_gpu_resource(resource_gpu, resource_name=None):
    """解析平台 GPU 配额写法（如 1、1(gpu,h100)、-1），返回 (gpu_num, gpu_type, resource_name)。"""
    resource_name = resource_name or os.getenv('GPU_RESOURCE_NAME', '') or 'nvidia.com/gpu'
    gpu_type = None
    gpu_num = 0
    raw = (resource_gpu or '').strip()
    if not raw:
        return gpu_num, gpu_type, resource_name

    match = re.search(r'[（(](.+?)[）)]', raw)
    if match:
        info = match.group(1).strip()
        raw = raw[:match.start()].strip()
        if info.lower() in GPU_RESOURCE_MAP:
            resource_name = GPU_RESOURCE_MAP[info.lower()]
        else:
            parts = [part.strip() for part in info.split(',') if part.strip()]
            if parts and parts[0].lower() in GPU_RESOURCE_MAP:
                resource_name = GPU_RESOURCE_MAP[parts[0].lower()]
                if len(parts) > 1:
                    gpu_type = parts[1].upper()
            elif info:
                gpu_type = info.upper()

    if raw and ',' not in raw:
        number = float(raw)
        gpu_num = int(number) if number == int(number) else number
    elif raw:
        # 显存/算力比例写法（如 1,2）：保留字符串，由调用方按非整卡模式处理
        gpu_num = raw
    return gpu_num, gpu_type, resource_name


def load_context(env=None):
    """读取平台环境变量，生成 CRD 构造上下文（纯函数，不访问集群）。"""
    env = os.environ if env is None else env

    def get(key, default=''):
        return env.get(key, default)

    gpu_num, gpu_type, gpu_resource_name = parse_gpu_resource(
        get('KFJ_TASK_RESOURCE_GPU', '0'), get('GPU_RESOURCE_NAME', ''))
    node_selector = parse_node_selector(get('KFJ_TASK_NODE_SELECTOR', 'cpu=true,train=true'))
    if gpu_type:
        node_selector['gpu-type'] = gpu_type
    default_pod_resources = get('DEFAULT_POD_RESOURCES', '')
    if default_pod_resources:
        # 配置非法时直接抛错，不能静默吞掉导致资源配额静默丢失
        default_pod_resources = json.loads(default_pod_resources)
    else:
        default_pod_resources = {}
    hubsecrets = [{'name': item.strip()} for item in get('HUBSECRET', 'hubsecret').split(',') if item.strip()]
    return {
        'namespace': get('KFJ_NAMESPACE', ''),
        'pipeline_id': get('KFJ_PIPELINE_ID', ''),
        'task_id': get('KFJ_TASK_ID', ''),
        'task_name': get('KFJ_TASK_NAME', ''),
        'pipeline_name': get('KFJ_PIPELINE_NAME', ''),
        'run_id': get('KFJ_RUN_ID', ''),
        'creator': get('KFJ_CREATOR', ''),
        'runner': get('KFJ_RUNNER', ''),
        'project_name': get('KFJ_TASK_PROJECT_NAME', 'public'),
        'task_images': get('KFJ_TASK_IMAGES', ''),
        'volume_mount_raw': get('KFJ_TASK_VOLUME_MOUNT', ''),
        'resource_cpu': get('KFJ_TASK_RESOURCE_CPU', ''),
        'resource_memory': get('KFJ_TASK_RESOURCE_MEMORY', ''),
        'default_pod_resources': default_pod_resources,
        'hubsecrets': hubsecrets,
        'scheduler_name': get('SCHEDULER', 'default-scheduler'),
        'image_pull_policy': get('IMAGE_PULL_POLICY', 'IfNotPresent'),
        'node_selector': node_selector,
        'gpu_num': gpu_num,
        'gpu_type': gpu_type,
        'gpu_resource_name': gpu_resource_name,
        'rdma_resource_name': get('RDMA_RESOURCE_NAME', ''),
        'rdma_resource': get('KFJ_TASK_RESOURCE_RDMA', '0'),
        'volumes': [],
        'volume_mounts': [],
    }


def make_job_name(prefix, pipeline_name):
    """生成 ≤54 字符且保留 4 位随机后缀的 k8s 作业名。"""
    safe = re.sub(r'[^a-z0-9-]', '-', (pipeline_name or 'job').lower()).strip('-') or 'job'
    suffix = uuid.uuid4().hex[:4]
    head = ('%s-%s' % (prefix.rstrip('-'), safe))[:54 - len(suffix) - 1].rstrip('-')
    return '%s-%s' % (head, suffix)


def _labels(ctx, name, job_type):
    return {
        'pipeline-id': ctx.get('pipeline_id', ''),
        'pipeline-name': ctx.get('pipeline_name', ''),
        'task-id': ctx.get('task_id', ''),
        'task-name': ctx.get('task_name', ''),
        'username': ctx.get('runner', ''),
        'component': name,
        'type': job_type,
        'run-id': ctx.get('run_id', ''),
    }


def _build_resources(ctx, with_gpu):
    resources = {
        'requests': {
            'cpu': ctx.get('resource_cpu', ''),
            'memory': ctx.get('resource_memory', ''),
        },
        'limits': {
            'cpu': ctx.get('resource_cpu', ''),
            'memory': ctx.get('resource_memory', ''),
        },
    }
    for section in ('requests', 'limits'):
        resources[section].update(copy.deepcopy(ctx.get('default_pod_resources', {})))
    if with_gpu:
        gpu_num = ctx.get('gpu_num', 0)
        gpu_resource_name = ctx.get('gpu_resource_name', 'nvidia.com/gpu')
        if isinstance(gpu_num, str):
            # 显存/算力比例等非整卡形式：按原样声明资源
            resources['requests'][gpu_resource_name] = gpu_num
            resources['limits'][gpu_resource_name] = gpu_num
        elif gpu_num is not None and gpu_num >= 1:
            resources['requests'][gpu_resource_name] = int(gpu_num)
            resources['limits'][gpu_resource_name] = int(gpu_num)
    return resources


def _build_container_env(ctx, with_gpu, extra_env=None):
    env = [
        {'name': 'NCCL_DEBUG', 'value': 'INFO'},
        {'name': 'GPU_NUM', 'value': str(int(ctx.get('gpu_num', 0)) if not isinstance(ctx.get('gpu_num', 0), str) else ctx.get('gpu_num', 0))},
    ]
    if with_gpu and not isinstance(ctx.get('gpu_num', 0), str) and int(ctx.get('gpu_num', 0)) < 0:
        # -1 表示共享占用 GPU 机器：使用宿主机可见 GPU，不声明整卡配额
        env.append({'name': 'NVIDIA_VISIBLE_DEVICES', 'value': 'all'})
    elif (not with_gpu) or (not isinstance(ctx.get('gpu_num', 0), str) and int(ctx.get('gpu_num', 0)) == 0):
        env.append({'name': 'NVIDIA_VISIBLE_DEVICES', 'value': 'none'})

    if extra_env:
        if isinstance(extra_env, dict):
            extra_env = [{'name': key, 'value': str(value)} for key, value in extra_env.items()]
        by_name = {item['name']: item for item in env}
        for item in extra_env:
            by_name[item['name']] = {'name': item['name'], 'value': str(item['value'])}
        env = list(by_name.values())
    return env


def build_pod_template(ctx, name, container_name, image, working_dir, command,
                       job_type, env_extra=None, command_list=None,
                       labels_extra=None, with_gpu=True):
    """构造分布式 CRD 的 Pod template（资源、GPU/RDMA、卷、亲和性统一处理）。"""
    labels = _labels(ctx, name, job_type)
    if labels_extra:
        labels.update(labels_extra)

    container = {
        'name': container_name,
        'image': image or ctx.get('task_images', ''),
        'imagePullPolicy': ctx.get('image_pull_policy', 'IfNotPresent'),
        'workingDir': working_dir,
        'env': _build_container_env(ctx, with_gpu, env_extra),
        'volumeMounts': ctx.get('volume_mounts', []),
        'resources': _build_resources(ctx, with_gpu),
    }
    if command_list is not None:
        if command_list:
            container['command'] = command_list
    else:
        container['command'] = ['bash', '-c', command]

    if with_gpu:
        gpu_num = ctx.get('gpu_num', 0)
        if not isinstance(gpu_num, str) and gpu_num is not None and gpu_num == -1:
            container['securityContext'] = {'privileged': True}
        rdma_resource_name = ctx.get('rdma_resource_name', '')
        rdma_raw = str(ctx.get('rdma_resource', '0') or '0')
        if rdma_resource_name and rdma_raw not in ('', '0'):
            rdma_count = int(rdma_raw)
            if rdma_count > 0:
                container['resources']['requests'][rdma_resource_name] = rdma_count
                container['resources']['limits'][rdma_resource_name] = rdma_count
                security_context = container.get('securityContext', {})
                capabilities = security_context.get('capabilities', {})
                capabilities['add'] = sorted(set(capabilities.get('add', []) + ['IPC_LOCK']))
                security_context['capabilities'] = capabilities
                container['securityContext'] = security_context

    node_selector = ctx.get('node_selector', {})
    pod_spec = {
        'restartPolicy': 'Never',
        'volumes': ctx.get('volumes', []),
        'imagePullSecrets': ctx.get('hubsecrets', []),
        'affinity': {
            'nodeAffinity': {
                'requiredDuringSchedulingIgnoredDuringExecution': {
                    'nodeSelectorTerms': [{
                        'matchExpressions': [
                            {'key': key, 'operator': 'In', 'values': [value]}
                            for key, value in node_selector.items()
                        ]
                    }] if node_selector else [],
                }
            },
            'podAntiAffinity': {
                'preferredDuringSchedulingIgnoredDuringExecution': [{
                    'weight': 5,
                    'podAffinityTerm': {
                        'topologyKey': 'kubernetes.io/hostname',
                        'labelSelector': {'matchLabels': {'component': name, 'type': job_type}},
                    },
                }]
            },
        },
        'containers': [container],
    }
    if job_type != 'volcanojob':
        pod_spec['schedulerName'] = ctx.get('scheduler_name', 'default-scheduler')

    return {
        'metadata': {
            'labels': labels,
            'annotations': {'project': ctx.get('project_name', 'public')},
        },
        'spec': pod_spec,
    }


def build_volcano_job(name, ctx, tasks, min_available=None, queue='default'):
    """构造 Volcano Job。tasks: [{name, replicas, image, working_dir, command, env, container_name}]。"""
    if not tasks:
        raise ValueError('Volcano Job 至少需要一个 task')
    task_specs = []
    total_replicas = 0
    for task in tasks:
        replicas = int(task['replicas'])
        if replicas < 1:
            raise ValueError('Volcano task %s 的 replicas 必须 >= 1' % task['name'])
        total_replicas += replicas
        env_extra = dict(task.get('env') or {})
        env_extra.setdefault('VC_TASK_ROLE', task['name'])
        template = build_pod_template(
            ctx=ctx, name=name,
            container_name=task.get('container_name', 'volcanojob'),
            image=task.get('image', ''),
            working_dir=task.get('working_dir', '/mnt/'),
            command=task.get('command', ''),
            job_type='volcanojob',
            env_extra=env_extra,
        )
        task_specs.append({
            'replicas': replicas,
            'name': task['name'],
            'template': template,
        })

    return {
        'apiVersion': 'batch.volcano.sh/v1alpha1',
        'kind': 'Job',
        'metadata': {
            'namespace': ctx.get('namespace', ''),
            'name': name,
            'labels': _labels(ctx, name, 'volcanojob'),
            'annotations': {'project': ctx.get('project_name', 'public')},
        },
        'spec': {
            'minAvailable': int(min_available) if min_available is not None else total_replicas,
            'schedulerName': 'volcano',
            'cleanPodPolicy': 'None',
            'plugins': {'env': [], 'svc': [], 'ssh': []},
            'queue': queue,
            'tasks': task_specs,
        },
    }


def build_pytorch_job(name, ctx, num_workers, image, working_dir, command,
                      env_extra=None, append_worker_args=None):
    """构造 Kubeflow PyTorchJob（Master 1 + Worker num_workers-1）。

    append_worker_args: 可选纯函数 (command, num_workers) -> command_str，
    用于 MindFormers 等需要把 worker 数/本机序号/master 地址作为位置参数追加的框架。
    """
    num_workers = int(num_workers)
    if num_workers < 1:
        raise ValueError('num_worker 必须 >= 1')

    def role_command(local_role):
        if append_worker_args is None:
            return command
        return append_worker_args(command, num_workers)

    master_template = build_pod_template(
        ctx=ctx, name=name, container_name='pytorch', image=image,
        working_dir=working_dir, command=role_command('master'),
        job_type='pytorchjob', env_extra=env_extra,
    )
    replicas_specs = {
        'Master': {
            'replicas': 1,
            'restartPolicy': 'Never',
            'template': master_template,
        }
    }
    worker_replicas = num_workers - 1
    if worker_replicas > 0:
        worker_template = build_pod_template(
            ctx=ctx, name=name, container_name='pytorch', image=image,
            working_dir=working_dir, command=role_command('worker'),
            job_type='pytorchjob', env_extra=env_extra,
        )
        replicas_specs['Worker'] = {
            'replicas': worker_replicas,
            'restartPolicy': 'Never',
            'template': worker_template,
        }

    return {
        'apiVersion': 'kubeflow.org/v1',
        'kind': 'PyTorchJob',
        'metadata': {
            'namespace': ctx.get('namespace', ''),
            'name': name,
            'labels': _labels(ctx, name, 'pytorchjob'),
            'annotations': {'project': ctx.get('project_name', 'public')},
        },
        'spec': {
            'backoffLimit': num_workers,
            'cleanPodPolicy': 'None',
            'pytorchReplicaSpecs': replicas_specs,
        },
    }


def build_mpirun_args(num_workers, command):
    """构造 MPIJob Launcher 的 mpirun 参数（命令按 shell 词法切分）。"""
    num_workers = int(num_workers)
    if num_workers < 1:
        raise ValueError('num_worker 必须 >= 1')
    return [
        '-np', str(num_workers),
        '--allow-run-as-root',
        '-bind-to', 'none',
        '-map-by', 'slot',
        '-x', 'LD_LIBRARY_PATH',
        '-x', 'PATH',
        '-mca', 'pml', 'ob1',
        '-mca', 'btl', '^openib',
    ] + shlex.split(command or '')


def build_mpijob(name, ctx, num_workers, launcher_image, worker_image,
                 working_dir, command, env_extra=None):
    """构造 Kubeflow MPIJob（Launcher 1 + Worker num_workers）。

    Worker 容器初始长时间 sleep，训练进程由 Launcher 的 mpirun 下发；
    Worker 挂 GPU/RDMA 配额，Launcher 只占 CPU/内存。
    """
    num_workers = int(num_workers)
    if num_workers < 1:
        raise ValueError('num_worker 必须 >= 1')
    working_dir = working_dir or ''

    launcher_template = build_pod_template(
        ctx=ctx, name=name, container_name='mpi-launcher',
        image=launcher_image, working_dir=working_dir, command=command,
        job_type='mpijob', env_extra=env_extra,
        command_list=['mpirun'] + build_mpirun_args(num_workers, command),
        labels_extra={'mpi-role': 'Launcher'}, with_gpu=False,
    )
    worker_template = build_pod_template(
        ctx=ctx, name=name, container_name='mpi-worker',
        image=worker_image, working_dir=working_dir, command=command,
        job_type='mpijob', env_extra=env_extra,
        command_list=['bash', '-c', 'sleep infinity'],
        labels_extra={'mpi-role': 'Worker'}, with_gpu=True,
    )

    return {
        'apiVersion': 'kubeflow.org/v1',
        'kind': 'MPIJob',
        'metadata': {
            'namespace': ctx.get('namespace', ''),
            'name': name,
            'labels': _labels(ctx, name, 'mpijob'),
            'annotations': {'project': ctx.get('project_name', 'public')},
        },
        'spec': {
            'slotsPerWorker': 1,
            'cleanPodPolicy': 'Running',
            'mpiReplicaSpecs': {
                'Launcher': {
                    'replicas': 1,
                    'restartPolicy': 'Never',
                    'template': launcher_template,
                },
                'Worker': {
                    'replicas': num_workers,
                    'restartPolicy': 'Never',
                    'template': worker_template,
                },
            },
        },
    }


def run_shell(shell):
    """执行命令并实时透传输出，返回退出码。"""
    print('begin run shell: %s' % shell, flush=True)
    cmd = subprocess.Popen(shell, stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdout=subprocess.PIPE, universal_newlines=True,
                           shell=True, bufsize=1)
    while True:
        line = cmd.stdout.readline()
        status = cmd.poll()
        if status is not None:
            print(status, line, end='', flush=True)
        else:
            print(line, end='', flush=True)
        if status == 0:
            print('shell finish %s' % status, flush=True)
            break
        if status in (-9, -15, 143, 127):
            print('shell finish %s' % status, flush=True)
            break
    return cmd.returncode


def _get_stern_pids():
    import psutil
    pids = []
    for proc in psutil.process_iter(['name', 'pid']):
        if 'stern' in (proc.info.get('name') or ''):
            pids.append(proc.info['pid'])
    return pids


def _kill_stern():
    import psutil
    for pid in _get_stern_pids():
        psutil.Process(pid).terminate()
        print('kill stern process %s' % pid, flush=True)


def _monitoring(k8s_client, crd_info, name, namespace, terminal_statuses):
    time.sleep(10)
    check_time = datetime.datetime.now()
    while True:
        crd = k8s_client.get_one_crd(
            group=crd_info['group'], version=crd_info['version'],
            plural=crd_info['plural'], namespace=namespace, name=name)
        if crd:
            status = (crd.get('status') or '').lower()
            print('%s status %s' % (crd_info['kind'], crd.get('status')), flush=True)
            if status not in ('running', 'created', ''):
                events = k8s_client.get_job_event(namespace=namespace, job_name=name)
                if events:
                    print(events[-1].get('message', ''), flush=True)
            if status in {item.lower() for item in terminal_statuses}:
                _kill_stern()
                break
        else:
            print('%s not exist' % crd_info['kind'], flush=True)
        # stern 跟踪时长有限，定期重启避免漏日志
        if (datetime.datetime.now() - check_time).total_seconds() > 3600:
            _kill_stern()
            check_time = datetime.datetime.now()
        time.sleep(60)


def launch_job(crd_info, name, body, success_statuses, ctx, k8s_client=None):
    """提交 CRD、汇聚日志、等待终态，返回进程退出码（成功 0 / 失败 1）。"""
    if k8s_client is None:
        from job.pkgs.k8s.py_k8s import K8s
        k8s_client = K8s()

    namespace = ctx.get('namespace', '')
    run_id = ctx.get('run_id', '')
    if run_id:
        print('delete old %s, run-id %s' % (crd_info['kind'], run_id), flush=True)
        k8s_client.delete_crd(
            group=crd_info['group'], version=crd_info['version'],
            plural=crd_info['plural'], namespace=namespace, labels={'run-id': run_id})
        time.sleep(10)
    k8s_client.delete_crd(
        group=crd_info['group'], version=crd_info['version'],
        plural=crd_info['plural'], namespace=namespace, name=name)
    time.sleep(10)

    print('create new %s %s' % (crd_info['kind'], name), flush=True)
    k8s_client.create_crd(
        group=crd_info['group'], version=crd_info['version'],
        plural=crd_info['plural'], namespace=namespace, body=body)
    time.sleep(10)

    terminal_statuses = set(success_statuses) | FAILED_STATUSES
    monitoring_thread = threading.Thread(
        target=_monitoring,
        args=(k8s_client, crd_info, name, namespace, terminal_statuses),
        daemon=True)
    monitoring_thread.start()

    while True:
        print('begin follow log\n>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>', flush=True)
        command = (
            "stern %s --namespace %s --since 10s "
            "--template '{{.PodName}} {{.Message}} {{\"\\n\"}}'" % (name, namespace))
        print(command, flush=True)
        run_shell(command)
        print('>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>\nend follow log', flush=True)
        time.sleep(10)

        crd = k8s_client.get_one_crd(
            group=crd_info['group'], version=crd_info['version'],
            plural=crd_info['plural'], namespace=namespace, name=name)
        if crd and crd.get('status') in terminal_statuses:
            break

    crd = k8s_client.get_one_crd(
        group=crd_info['group'], version=crd_info['version'],
        plural=crd_info['plural'], namespace=namespace, name=name)
    final_status = (crd or {}).get('status')
    print('%s %s finished, status %s' % (crd_info['kind'], name, final_status), flush=True)
    return 0 if final_status in success_statuses else 1


def resolve_volumes(ctx, k8s_client=None):
    """把 KFJ_TASK_VOLUME_MOUNT 解析成 volumes/volumeMounts 注入 ctx。"""
    if k8s_client is None:
        from job.pkgs.k8s.py_k8s import K8s
        k8s_client = K8s()
    volumes, volume_mounts = k8s_client.get_volume_mounts(
        ctx.get('volume_mount_raw', ''), ctx.get('creator', ''))
    ctx['volumes'] = volumes
    ctx['volume_mounts'] = volume_mounts
    return ctx
