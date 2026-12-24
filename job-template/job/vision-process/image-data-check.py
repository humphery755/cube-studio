# -*- coding: utf-8 -*-
"""vision-process 图片质量评估（S1）。

基础指标（始终计算）+ 近似重复（--hash-dup）+ 全参考 PSNR/SSIM（--reference）。
产出 quality_report.json / quality_metrics.csv / plots/（对齐官方约定）。
依赖 numpy + scipy + matplotlib（零 cv2/skimage）。
"""
import argparse
import csv
import json
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')
DUP_HAMMING = 5
MAX_PIXELS = 8192 * 8192  # 单图像素上限（防图像炸弹）
HIGH_BIT_DEPTH_MODES = ('I;16', 'I;16B', 'I;16L', 'I', 'F')  # convert('L') 会静默截断，显式拒绝


def collect_images(images_dir):
    """递归收集图像（扩展名过滤，排序稳定）；空集显式报错。"""
    found = []
    for root, _dirs, files in os.walk(images_dir):
        for name in files:
            if name.lower().endswith(IMAGE_EXTS):
                found.append(os.path.join(root, name))
    found.sort()
    if not found:
        raise ValueError('目录 %s 下未找到图像文件（支持 %s）' % (images_dir, ','.join(IMAGE_EXTS)))
    return found


def basic_metrics(img):
    """单图基础指标（官方列名）。高位深/超限像素显式拒绝（不产出失真报告）。"""
    if img.mode in HIGH_BIT_DEPTH_MODES:
        raise ValueError('不支持位深模式 %s（convert 会静默截断）——请先转 8bit' % img.mode)
    if img.size[0] * img.size[1] > MAX_PIXELS:
        raise ValueError('图像 %dx%d 超像素上限 %d' % (img.size[0], img.size[1], MAX_PIXELS))
    rgb = np.asarray(img.convert('RGB'), dtype=np.float64)
    gray = np.asarray(img.convert('L'), dtype=np.float64)
    h, w = gray.shape
    hist = np.histogram(gray, bins=256, range=(0, 256))[0] / gray.size
    nonzero = hist[hist > 0]
    # 两轴梯度幅值（单轴 sobel 对另一朝向的边缘失明）
    gx = ndimage.sobel(gray, axis=1)
    gy = ndimage.sobel(gray, axis=0)
    edges = np.hypot(gx, gy)
    return {
        'img_w': int(w),
        'img_h': int(h),
        'aspect': float(w / h) if h else 0.0,
        'brightness_mean': float(gray.mean()),
        'blur_metric': float(ndimage.laplace(gray).var()),
        'contrast': float(gray.std()),
        'overexposed_ratio': float((gray >= 250).mean()),
        'underexposed_ratio': float((gray <= 5).mean()),
        'entropy': float(-np.sum(nonzero * np.log2(nonzero))),
        'r_mean': float(rgb[:, :, 0].mean()),
        'g_mean': float(rgb[:, :, 1].mean()),
        'b_mean': float(rgb[:, :, 2].mean()),
        'edge_density': float((np.abs(edges) > 50).mean()),
    }


def ahash(img):
    """16x16 均值哈希（返回布尔数组）。"""
    small = np.asarray(img.convert('L').resize((16, 16), Image.BILINEAR), dtype=np.float64)
    return (small > small.mean()).ravel()


def hamming(a, b):
    return int(np.count_nonzero(np.asarray(a) != np.asarray(b)))


def psnr(a, b):
    """峰值信噪比（0-255 值域）；完全一致返回 inf。"""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    mse = float(((a - b) ** 2).mean())
    if mse == 0.0:
        return float('inf')
    return float(10.0 * np.log10(255.0 ** 2 / mse))


def ssim(a, b, window=11):
    """结构相似度（uniform_filter 窗实现；图小于窗口时缩窗）。"""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    h, w = a.shape
    win = max(1, min(window, h, w))
    if win % 2 == 0:
        win -= 1

    def filt(x):
        return ndimage.uniform_filter(x, size=win)

    mu_a, mu_b = filt(a), filt(b)
    sigma_a2 = filt(a * a) - mu_a ** 2
    sigma_b2 = filt(b * b) - mu_b ** 2
    sigma_ab = filt(a * b) - mu_a * mu_b
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    score = ((2 * mu_a * mu_b + c1) * (2 * sigma_ab + c2)) / (
        (mu_a ** 2 + mu_b ** 2 + c1) * (sigma_a2 + sigma_b2 + c2))
    return float(score.mean())


def _find_duplicates(images):
    """aHash 汉明距离 ≤ DUP_HAMMING 分组（传递闭包）。"""
    hashes = [ahash(Image.open(p)) for p in images]
    parent = list(range(len(images)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(images)):
        for j in range(i + 1, len(images)):
            if hamming(hashes[i], hashes[j]) <= DUP_HAMMING:
                parent[find(i)] = find(j)
    groups = {}
    for idx in range(len(images)):
        groups.setdefault(find(idx), []).append(os.path.basename(images[idx]))
    return [sorted(members) for members in groups.values() if len(members) > 1]


def _plot_metrics(rows, output_dir):
    """每指标直方图 + 箱线图（matplotlib Agg）。"""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    plots_dir = os.path.join(output_dir, 'plots')
    os.makedirs(plots_dir, exist_ok=True)
    numeric_keys = [k for k in rows[0] if k not in ('image',) and isinstance(rows[0][k], (int, float))]
    for key in numeric_keys:
        values = [r[key] for r in rows if np.isfinite(r[key])]
        if not values:
            continue
        fig, axes = plt.subplots(1, 2, figsize=(10, 4))
        axes[0].hist(values, bins=min(20, max(5, len(values))))
        axes[0].set_title('%s histogram' % key)
        axes[1].boxplot(values)
        axes[1].set_title('%s boxplot' % key)
        fig.tight_layout()
        fig.savefig(os.path.join(plots_dir, '%s.png' % key))
        plt.close(fig)
    return plots_dir


def main(argv=None):
    parser = argparse.ArgumentParser(description='vision-process 图片质量评估')
    parser.add_argument('--images', required=True, help='待评估图片目录')
    parser.add_argument('--reference', default='', help='参考图（启用全参考 PSNR/SSIM）')
    parser.add_argument('--output', required=True, help='输出目录')
    parser.add_argument('--hash-dup', default='false', help='启用近似重复检测 true/false')
    parser.add_argument('--plots', default='true', help='生成可视化图表 true/false')
    args = parser.parse_args(argv)

    images = collect_images(args.images)
    os.makedirs(args.output, exist_ok=True)
    reference = None
    if args.reference:
        reference = Image.open(args.reference).convert('RGB')

    rows = []
    for path in images:
        img = Image.open(path)
        row = {'image': os.path.basename(path)}
        row.update(basic_metrics(img))
        if reference is not None:
            rgb = np.asarray(img.convert('RGB'), dtype=np.float64)
            ref = np.asarray(reference.resize(img.size), dtype=np.float64)
            row['psnr'] = psnr(rgb, ref)
            row['ssim'] = ssim(np.asarray(img.convert('L'), dtype=np.float64),
                               np.asarray(reference.resize(img.size).convert('L'), dtype=np.float64))
        rows.append(row)

    fieldnames = list(rows[0].keys())
    with open(os.path.join(args.output, 'quality_metrics.csv'), 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    duplicates = _find_duplicates(images) if args.hash_dup.lower() == 'true' else []
    report = {
        'images': len(rows),
        'reference': os.path.basename(args.reference) if args.reference else None,
        'duplicates': duplicates,
        'metrics': rows,
    }
    with open(os.path.join(args.output, 'quality_report.json'), 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    plots_dir = None
    if args.plots.lower() == 'true':
        plots_dir = _plot_metrics(rows, args.output)

    print('已评估 %d 张图像；重复组 %d；报告 → %s%s' % (
        len(rows), len(duplicates), args.output,
        '；图表 → %s' % plots_dir if plots_dir else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
