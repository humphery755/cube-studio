# -*- coding: utf-8 -*-
"""测试辅助：按文件名加载带连字符的运行模块（如 clean-data.py）。

PYTHONPATH=job/nlp-process 已把算子目录置于路径上，`from common import ...`
等模块内引用可正常解析。
"""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OP_DIR = os.path.dirname(HERE)


def load_module(name):
    """name 为带连字符的文件名（不含 .py），返回模块对象。"""
    path = os.path.join(OP_DIR, name + '.py')
    module_name = name.replace('-', '_')
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module