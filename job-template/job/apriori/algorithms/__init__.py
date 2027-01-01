"""算法注册表：算法名 → AlgorithmSpec(train/predict/evaluate)"""
from collections import namedtuple

AlgorithmSpec = namedtuple('AlgorithmSpec', ['train', 'predict', 'evaluate'])
ALGORITHMS = {}


def _register(name, module):
    ALGORITHMS[name] = AlgorithmSpec(
        getattr(module, 'train', None),
        getattr(module, 'predict', None),
        getattr(module, 'evaluate', None),
    )


from . import apriori as _apriori  # noqa: E402

_register('apriori', _apriori)
