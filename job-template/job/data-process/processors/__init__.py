"""处理器注册表：process_type → 处理器函数

处理器签名统一为 (args, 输入DataFrame列表) -> {输出文件名: DataFrame}。
单输出算子固定用 key 'output.csv'；多输出算子（如行拆分）用各自的文件名。
校验失败一律抛 ValueError，由 launcher 以退出码 1 暴露，不做静默兜底。
"""

REGISTRY = {}


def register(name):
    def decorator(fn):
        REGISTRY[name] = fn
        return fn

    return decorator


def single_input(dfs, name):
    """取唯一输入表；单输入算子收到多张表时明确报错"""
    if len(dfs) != 1:
        raise ValueError('%s 只接受一个输入文件，当前收到 %d 个' % (name, len(dfs)))
    return dfs[0]


# 导入各算子模块即完成注册（新增算子域时在此登记）
from . import cleaning  # noqa: E402,F401
from . import encoding  # noqa: E402,F401
from . import stats  # noqa: E402,F401
from . import transform  # noqa: E402,F401
from . import reshape  # noqa: E402,F401
