"""纯标准库采样工具（可单测，不依赖 numpy/torch）。"""
import random


def sample_negatives(positive_ids, vocab_size, count, seed):
    """为每条正样本采样 count 个与正样本不同的负样本 id（编码区间 1..vocab_size-1）。"""
    if count <= 0:
        raise ValueError('负采样数量必须为正整数: %s' % count)
    if vocab_size < 2:
        raise ValueError('词表过小（vocab_size=%d），无法采样负样本' % vocab_size)
    rng = random.Random(seed)
    all_ids = list(range(1, vocab_size))
    rows = []
    for pos_id in positive_ids:
        pos_id = int(pos_id)
        if pos_id <= 0 or pos_id >= vocab_size:
            raise ValueError('正样本 id 越界: %s（词表范围 1..%d）' % (pos_id, vocab_size - 1))
        pool = [candidate for candidate in all_ids if candidate != pos_id]
        if len(pool) >= count:
            rows.append(rng.sample(pool, count))
        else:
            rows.append([rng.choice(pool) for _ in range(count)])
    return rows
