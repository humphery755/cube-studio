#!/usr/bin/env python3
"""同步 k8s overlay 的 configmap 覆盖文件（config.py / project.py / entrypoint.sh）与镜像源一致。

configmap kubeflow-dashboard-config 以 subPath 覆盖镜像内 /home/myapp/myapp/{config.py,project.py}
与 /entrypoint.sh（见 install/kubernetes/cube/base/deploy-*.yaml），overlay 版本漂移会让 prod 跑旧配置。
- project.py / entrypoint.sh：与镜像源逐字节一致（myapp/project.py、install/docker/entrypoint.sh）。
- config.py：myapp/config.py 全文，仅替换 overlay-only 标记块（运维编辑的集群列表与生产默认标注平台入口）。
  标记块以外的内容只认镜像源；需要改其它项时先改 myapp/config.py 再跑本脚本。
守卫单测：myapp/tests/admin/test_k8s_overlay_sync.py。

用法：python install/kubernetes/cube/overlays/sync_config.py
"""
import re
import shutil
from pathlib import Path

OVERLAY_DIR = Path(__file__).resolve().parent / 'config'
REPO_DIR = Path(__file__).resolve().parents[4]
MAIN_CONFIG = REPO_DIR / 'myapp' / 'config.py'
MAIN_PROJECT = REPO_DIR / 'myapp' / 'project.py'
IMAGE_ENTRYPOINT = REPO_DIR / 'install' / 'docker' / 'entrypoint.sh'

# 标记块名 → (myapp/config.py 中被整段替换的片段, 正则 flags)
REGIONS = {
    'CLUSTERS': (r'^CLUSTERS=\{.*?^HOST = CLUSTERS\[ENVIRONMENT\]\.get\(\'HOST\',None\)\n', re.S | re.M),
    'LABEL_STUDIO': (r'^LABEL_STUDIO_URL = [^\n]*\n^LABEL_STUDIO_HOST = [^\n]*\n', re.M),
}
FLAGS = re.S | re.M


def extract_overlay_blocks(overlay_text):
    blocks = {}
    for name in REGIONS:
        match = re.search(
            r'^# \[overlay-only:%s\][^\n]*\n.*?^# \[/overlay-only:%s\]\n' % (re.escape(name), re.escape(name)),
            overlay_text, FLAGS)
        if not match:
            raise ValueError('overlay config.py 缺少标记块 %s' % name)
        blocks[name] = match.group(0)
    return blocks


def build_overlay_config(main_text, blocks):
    text = main_text
    for name, (pattern, flags) in REGIONS.items():
        text, count = re.subn(pattern, lambda _match: blocks[name], text, flags=flags)
        if count != 1:
            raise ValueError('myapp/config.py 中 %s 区域匹配到 %d 处（应为 1 处）' % (name, count))
    return text


def main():
    overlay_config = OVERLAY_DIR / 'config.py'
    blocks = extract_overlay_blocks(overlay_config.read_text(encoding='utf-8'))
    overlay_config.write_text(
        build_overlay_config(MAIN_CONFIG.read_text(encoding='utf-8'), blocks), encoding='utf-8')
    shutil.copyfile(MAIN_PROJECT, OVERLAY_DIR / 'project.py')
    shutil.copyfile(IMAGE_ENTRYPOINT, OVERLAY_DIR / 'entrypoint.sh')
    print('已同步 %s' % OVERLAY_DIR)


if __name__ == '__main__':
    main()
