"""Notebook 环境镜像保存（L48-12）。

复用 `view_docker.py` 的既有提交链路（同节点 commit pod + docker/nerdctl login/commit/push +
socket 挂载 + privileged），并补齐官方文档要求的 `--change`：先 inspect 原镜像的
ENTRYPOINT/CMD，commit 时写回，避免调试/notebook 启动命令覆盖原镜像入口。
目标镜像默认 `NOTEBOOK_TARGET_IMAGES`（缺省 `PUSH_REPOSITORY_ORG + jupyter-user:{name}`）。
"""
import shlex

from flask_babel import gettext as __

from myapp import conf

DEFAULT_TARGET_TEMPLATE = 'jupyter-user:{name}'


def default_target_image(notebook):
    template = conf.get('NOTEBOOK_TARGET_IMAGES') or (
        conf.get('PUSH_REPOSITORY_ORG', 'ccr.ccs.tencentyun.com/cube-studio/') + DEFAULT_TARGET_TEMPLATE)
    return str(template).replace('{name}', notebook.name)


def select_repository(target_image, repositories, username=''):
    """按目标镜像匹配镜像仓库配置；优先自己创建的、server 匹配最长的。"""
    if not target_image or '/' not in target_image:
        raise ValueError(__('目标镜像名称不符合规范（缺少仓库地址/项目路径）：%r') % target_image)
    candidates = [repo for repo in repositories if getattr(repo, 'server', '') and repo.server in target_image]
    if not candidates:
        repo_host = target_image[:target_image.index('/')]
        raise ValueError(__('构建推送镜像前，请先添加镜像仓库信息：%s') % repo_host)

    def _owned(repo):
        created_by = getattr(repo, 'created_by', None)
        return getattr(created_by, 'username', '') == username and bool(username)

    return max(candidates, key=lambda repo: len(repo.server) + 1000 * int(_owned(repo)))


def build_login_command(cli, repository):
    server = repository.server[:repository.server.index('/')] if '/' in repository.server else repository.server
    return '%s login --username %s --password %s %s' % (cli, repository.user, repository.password, server)


def build_commit_script(cli, container_id, target_image, source_image='', login_command=''):
    """生成 commit pod 内执行的 sh 脚本：inspect 原入口 → --change 写回 → commit → push。"""
    commit_cli = 'nerdctl --namespace k8s.io' if cli == 'nerdctl' else cli
    lines = ['set -e']
    if login_command:
        lines.append(login_command)
    if source_image:
        image = shlex.quote(source_image)
        lines.append("ENTRY=$(%s inspect --format '{{json .Config.Entrypoint}}' %s)" % (commit_cli, image))
        lines.append('if [ "$ENTRY" != "null" ] && [ -n "$ENTRY" ]; then set -- "$@" --change "ENTRYPOINT $ENTRY"; fi')
        lines.append("CMD=$(%s inspect --format '{{json .Config.Cmd}}' %s)" % (commit_cli, image))
        lines.append('if [ "$CMD" != "null" ] && [ -n "$CMD" ]; then set -- "$@" --change "CMD $CMD"; fi')
    lines.append('%s commit "$@" %s %s && %s push %s' % (
        commit_cli, shlex.quote(container_id), shlex.quote(target_image),
        commit_cli, shlex.quote(target_image)))
    return '\n'.join(lines)


def find_running_container(k8s_client, namespace, pod_name, container_name):
    """读取运行中 notebook pod 的 nodeName 与 container_id；缺失/非运行态显式报错。"""
    from kubernetes.client.rest import ApiException
    try:
        pod = k8s_client.v1.read_namespaced_pod(name=pod_name, namespace=namespace)
    except ApiException as e:
        if e.status == 404:
            raise ValueError(__('没有发现正在运行的 notebook 容器 %s/%s，请先启动 notebook') % (namespace, pod_name))
        raise
    phase = getattr(pod.status, 'phase', '')
    if phase != 'Running':
        raise ValueError(__('notebook 容器 %s/%s 当前状态为 %s，非 Running 无法保存镜像')
                         % (namespace, pod_name, phase or 'Unknown'))
    node_name = getattr(pod.spec, 'node_name', '') or ''
    if not node_name:
        raise ValueError(__('notebook 容器 %s/%s 未调度到节点，无法保存镜像') % (namespace, pod_name))
    statuses = getattr(pod.status, 'container_statuses', None) or []
    matched = [item for item in statuses if getattr(item, 'name', '') == container_name]
    if not matched:
        names = [getattr(item, 'name', '') for item in statuses]
        raise ValueError(__('notebook 容器中未找到容器 %s（现有：%s）') % (container_name, ','.join(names)))
    container_id = (getattr(matched[0], 'container_id', '') or '')
    container_id = container_id.replace('docker://', '').replace('containerd://', '')
    if not container_id:
        raise ValueError(__('notebook 容器 %s 的 container_id 为空，无法保存镜像') % container_name)
    return node_name, container_id


def save_notebook_image(notebook, k8s_client, repositories=None, target_image=None, username=None):
    """把运行中的 notebook 容器 commit 并 push 为用户镜像（通过 commit pod 在所在节点执行）。"""
    if notebook.project is None:
        raise ValueError(__('notebook %s 缺少项目组') % notebook.name)
    if not notebook.created_by:
        raise ValueError(__('notebook %s 缺少创建者') % notebook.name)
    owner = notebook.created_by.username
    namespace = notebook.namespace or notebook.project.notebook_namespace
    pod_name = notebook.name
    container_name = notebook.name
    node_name, container_id = find_running_container(k8s_client, namespace, pod_name, container_name)
    target_image = target_image or default_target_image(notebook)
    if repositories is None:
        from myapp import db
        from myapp.models.model_job import Repository
        repositories = db.session.query(Repository).all()
    repository = select_repository(target_image, repositories, username=username or owner)
    cli = notebook.project.cluster.get('CONTAINER_CLI', 'docker')
    login_command = build_login_command(cli, repository)
    script = build_commit_script(cli, container_id, target_image,
                                 source_image=notebook.images or '',
                                 login_command=login_command)
    commit_pod_name = 'notebook-commit-%s-%s' % (owner, notebook.id)
    socket_mount = notebook.project.cluster['DOCKER_SOCKET'] if 'docker' in cli else notebook.project.cluster['CONTAINERD_SOCKET']
    hubsecrets = list(conf.get('HUBSECRET', []))
    for repo in repositories:
        created_by = getattr(repo, 'created_by', None)
        hubsecret = getattr(repo, 'hubsecret', '')
        if hubsecret and getattr(created_by, 'username', '') == owner:
            hubsecrets.append(hubsecret)
    hubsecrets = list(set(hubsecrets))
    commit_image = conf.get('NERDCTL_IMAGES', 'nerdctl:xx') if 'nerdctl' in cli else conf.get('DOCKER_IMAGES', 'docker:xx')
    command = ['sh', '-c', script]
    k8s_client.create_debug_pod(
        namespace=namespace,
        name=commit_pod_name,
        command=command,
        labels={"app": "notebook-save", "user": owner, "pod-type": "notebook-save"},
        annotations={'project': notebook.project.name},
        args=None,
        volume_mount=socket_mount,
        working_dir='/',
        node_selector=None,
        resource_memory='0~10G',
        resource_cpu='0~10',
        resource_gpu='0',
        image_pull_policy='IfNotPresent',
        image_pull_secrets=hubsecrets,
        image=commit_image,
        hostAliases=conf.get('HOSTALIASES', ''),
        env={"USERNAME": owner},
        privileged=True,
        accounts=None,
        username=owner,
        node_name=node_name,
    )
    return {
        'pod_name': commit_pod_name,
        'namespace': namespace,
        'target_image': target_image,
        'source_image': notebook.images or '',
        'container_id': container_id,
        'node_name': node_name,
        'repository': {'server': repository.server, 'user': repository.user},
        'command': command,
    }
