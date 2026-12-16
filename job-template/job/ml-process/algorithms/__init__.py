"""算法注册表：算法名 → (estimator 工厂, 任务类型)

注册名 = 平台种子键名转下划线（random-forest → random_forest）。
task_type ∈ {'classification','regression','clustering','timeseries'}。
"""
from collections import namedtuple

AlgorithmSpec = namedtuple('AlgorithmSpec', ['factory', 'task_type'])

ALGORITHMS = {}


def register(name, task_type):
    def decorator(factory):
        ALGORITHMS[name] = AlgorithmSpec(factory, task_type)
        return factory

    return decorator


# 导入各算法模块即完成注册（新增算法时在此登记）
from . import boosting  # noqa: E402,F401
from . import discriminant  # noqa: E402,F401
from . import linear  # noqa: E402,F401
from . import neighbors  # noqa: E402,F401
from . import timeseries  # noqa: E402,F401
from . import tree  # noqa: E402,F401
