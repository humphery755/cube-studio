"""用户工作区样例目录的增量下发：只补缺失文件，不覆盖用户改动、不删除用户文件。"""

import os
import shutil


def sync_example_files(src_root, dst_root):
    for base, _, files in os.walk(src_root):
        for name in files:
            src = os.path.join(base, name)
            dst = os.path.join(dst_root, os.path.relpath(src, src_root))
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy(src, dst)
