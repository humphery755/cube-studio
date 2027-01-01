"""数据集划分工具（纯标准库，可单测）。"""
import random


def split_train_val_test(n_rows, test_size, seed, val_ratio=0.1):
    """按 test_size 留出测试集，再从剩余部分按 val_ratio 留出验证集。"""
    if n_rows < 3:
        raise ValueError('样本数至少为 3 才能划分训练/验证/测试集，当前: %d' % n_rows)
    if not (0 < test_size < 1):
        raise ValueError('--test_size 必须在 (0, 1) 之间，当前: %s' % test_size)
    n_test = int(round(n_rows * test_size))
    if n_test < 1 or n_test >= n_rows:
        raise ValueError('--test_size=%s 在 %d 条样本上无法切出有效测试集' % (test_size, n_rows))
    remaining = n_rows - n_test
    n_val = int(round(remaining * val_ratio))
    if n_val < 1:
        n_val = 1
    if n_val >= remaining:
        raise ValueError('样本数不足以切出训练集与验证集: n=%d, n_test=%d' % (n_rows, n_test))
    indices = list(range(n_rows))
    rng = random.Random(seed)
    rng.shuffle(indices)
    test_idx = indices[:n_test]
    val_idx = indices[n_test:n_test + n_val]
    train_idx = indices[n_test + n_val:]
    return train_idx, val_idx, test_idx


def split_train_test(n_rows, test_size, seed):
    """只切训练/测试集（召回模型无需验证集）。"""
    if n_rows < 2:
        raise ValueError('样本数至少为 2 才能划分训练/测试集，当前: %d' % n_rows)
    if not (0 < test_size < 1):
        raise ValueError('--test_size 必须在 (0, 1) 之间，当前: %s' % test_size)
    n_test = int(round(n_rows * test_size))
    if n_test < 1 or n_test >= n_rows:
        raise ValueError('--test_size=%s 在 %d 条样本上无法切出有效测试集' % (test_size, n_rows))
    indices = list(range(n_rows))
    rng = random.Random(seed)
    rng.shuffle(indices)
    return indices[n_test:], indices[:n_test]
