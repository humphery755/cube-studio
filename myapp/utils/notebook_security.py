"""notebook Jupyter 密码保护（04-管理.md G4-1）。

平台为每个 notebook 生成随机 token 并注入 `--ServerApp.token=$JUPYTER_TOKEN` 启动命令；
k8s 内直连容器端口须带 token，istio 平台入口自动附带 `?token=`（体验不变，免二次登录）。
token 存 notebook.expand['jupyter_token']（无需加表迁移；存量 notebook 无该键时 ensure 时补生成）。
"""
import json
import secrets
import urllib.parse

# 走 jupyter lab 启动命令的 IDE 类型（其余 theia/matlab/rstudio 由各自入口负责）
JUPYTER_IDE_TYPES = ('jupyter', 'bigdata', 'machinelearning', 'deeplearning')


def ensure_jupyter_token(notebook):
    """notebook 需要 jupyter token：expand 缺失则生成并写回（调用方负责 commit）。

    兼容存量 notebook：无 jupyter_token 键的 expand 也补生成，走原逻辑不崩。
    """
    expand = json.loads(notebook.expand) if notebook.expand else {}
    token = expand.get('jupyter_token', '')
    if not token:
        token = secrets.token_urlsafe(16)
        expand['jupyter_token'] = token
        notebook.expand = json.dumps(expand, ensure_ascii=False)
    return token


def append_token_param(url, token):
    """平台访问入口 URL 自动附带 ?token=，实现 token 自动登录（体验不变）。

    处理三种形态：无 query、带 query、带 fragment（`url?path#frag` 插入到 fragment 前）。
    """
    if not token:
        return url
    token = urllib.parse.quote(str(token), safe='')
    if '#' in url:
        path, fragment = url.split('#', 1)
        # `url?#frag` 的 query 为空：去掉悬空分隔符，直接拼 token
        if path.endswith('?'):
            path = path[:-1]
            sep = '?'
        else:
            sep = '&' if '?' in path else '?'
        return '%s%stoken=%s#%s' % (path, sep, token, fragment)
    sep = '&' if '?' in url else '?'
    return '%s%stoken=%s' % (url, sep, token)


def jupyter_lab_command(pre_command, notebook_dir, port, base_url):
    """jupyter lab 启动命令：token 由环境变量 JUPYTER_TOKEN 注入，容器直连须携带该 token。"""
    return ["sh", "-c", "%s jupyter lab --notebook-dir=%s --ip=0.0.0.0 "
                        "--no-browser --allow-root --port=%s "
                        "--ServerApp.token=$JUPYTER_TOKEN --ServerApp.disable_check_xsrf=True "
                        "--NotebookApp.allow_origin='*' "
                        "--NotebookApp.base_url=%s" % (pre_command, notebook_dir, port, base_url)]