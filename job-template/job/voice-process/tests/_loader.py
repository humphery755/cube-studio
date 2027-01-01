# -*- coding: utf-8 -*-
"""测试辅助：按文件名加载带连字符的运行模块（clean-audio-dataset 等）。"""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OP_DIR = os.path.dirname(HERE)


def load_module(name):
    path = os.path.join(OP_DIR, name + '.py')
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
