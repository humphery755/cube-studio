# -*- coding: utf-8 -*-
"""vision-process 图像批处理算子（S1）。

对 --input_dir 下图像批量执行单一处理（--deal_type）后按原目录结构写入 --save_dir。
参数契约对齐官方 05-任务模板/07-多媒体CV语音.md vision-process 节；实现用 PIL+numpy（零 cv2 依赖）。
"""
import argparse
import os
import random
import sys

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')
MAX_OUTPUT_PIXELS = 8192 * 8192  # 单图输出像素上限（防内存炸弹）

# 各 deal_type 支持的二级参数键（未知键显式报错，不静默忽略）
ALLOWED_KWARGS = {
    'blur': {'sigma'},
    'resize': {'keep_ratio'},
    'normalize': {'per_channel'},
    'equalize': set(),
    'cvtcolor': set(),
    'cropping': {'anchor'},
    'augmentation': {'direction', 'degree', 'factor'},
}


def parse_kwarg(raw):
    """二级参数 `k=v,k=v` → dict；非法形态显式报错（不静默忽略）。"""
    if not raw:
        return {}
    result = {}
    for item in raw.split(','):
        item = item.strip()
        if '=' not in item or not item.split('=', 1)[0].strip():
            raise ValueError('deal_kwarg 非法（期望 k=v,k=v 形态）: %r' % item)
        key, value = item.split('=', 1)
        if not value.strip():
            raise ValueError('deal_kwarg 的键 %s 缺少值: %r' % (key.strip(), item))
        result[key.strip()] = value.strip()
    return result


def iter_images(input_dir):
    """递归收集图像（扩展名过滤，排序稳定）；空集显式报错。"""
    found = []
    for root, _dirs, files in os.walk(input_dir):
        for name in files:
            if name.lower().endswith(IMAGE_EXTS):
                found.append(os.path.join(root, name))
    found.sort()
    if not found:
        raise ValueError('目录 %s 下未找到图像文件（支持 %s）' % (input_dir, ','.join(IMAGE_EXTS)))
    return found


def _bool(value, key):
    v = str(value).lower()
    if v not in ('true', 'false'):
        raise ValueError('%s 期望 true/false，当前: %r' % (key, value))
    return v == 'true'


def _float(value, key):
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError('%s 期望浮点数，当前: %r' % (key, value))


def _int(value, what):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError('deal_type=%s 的 deal_arg 期望整数，当前: %r' % (what, value))


def apply_deal(img, deal_type, deal_arg, kwargs):
    """单图处理。deal_arg 语义随 deal_type 变（见 README 参数表）；非法值显式报错。"""
    arg = (deal_arg or '').strip()
    allowed = ALLOWED_KWARGS.get(deal_type)
    if allowed is None:
        raise ValueError('未支持的 deal_type %r（可用 %s）' % (deal_type, '/'.join(ALLOWED_KWARGS)))
    unknown = set(kwargs) - allowed
    if unknown:
        raise ValueError('deal_type=%s 不支持 kwarg 键 %s（可用: %s）'
                         % (deal_type, sorted(unknown), sorted(allowed) or '无'))

    if deal_type == 'blur':
        diameter = _int(arg or '5', 'blur')
        radius = max(1, diameter) / 2.0
        if 'sigma' in kwargs:
            return img.filter(ImageFilter.GaussianBlur(radius=radius, sigma=_float(kwargs['sigma'], 'sigma')))
        return img.filter(ImageFilter.GaussianBlur(radius=radius))

    if deal_type == 'resize':
        w, h = img.size
        keep_ratio = _bool(kwargs.get('keep_ratio', 'false'), 'keep_ratio')
        if 'x' in arg.lower():
            tw_s, th_s = arg.lower().split('x', 1)
            tw, th = _int(tw_s, 'resize'), _int(th_s, 'resize')
            if keep_ratio:
                scale = min(tw / w, th / h)
                return img.resize((max(1, int(w * scale)), max(1, int(h * scale))))
            target = (tw, th)
        else:
            short = _int(arg or '640', 'resize')
            if w <= h:
                target = (short, max(1, int(h * short / w)))
            else:
                target = (max(1, int(w * short / h)), short)
        if target[0] * target[1] > MAX_OUTPUT_PIXELS:
            raise ValueError('resize 输出尺寸 %dx%d 超上限 %d 像素' % (target[0], target[1], MAX_OUTPUT_PIXELS))
        return img.resize(target)

    if deal_type == 'normalize':
        # 值域线性拉伸到 [0,255]（deal_arg 为目标上限占位，当前固定 255）；per_channel 逐通道
        arr = np.asarray(img).astype(np.float32)
        per_channel = _bool(kwargs.get('per_channel', 'true'), 'per_channel')
        # axis=None 才是全局归约（axis=() 不归约会产出全黑）；逐通道仅对 3D 有效
        axes = (0, 1) if per_channel and arr.ndim == 3 else None
        lo = arr.min(axis=axes, keepdims=True)
        hi = arr.max(axis=axes, keepdims=True)
        span = np.where(hi > lo, hi - lo, 1.0)
        stretched = np.clip((arr - lo) / span * 255.0, 0, 255).astype(np.uint8)
        return Image.fromarray(stretched)

    if deal_type == 'equalize':
        return ImageOps.equalize(img)

    if deal_type == 'cvtcolor':
        space = arg.lower()
        if space == 'gray':
            return img.convert('L')
        if space == 'rgb':
            return img.convert('RGB')
        raise ValueError('cvtcolor 暂不支持色彩空间 %r（PNG/JPG 无 bgr/hsv 容器，可用 gray/rgb）' % arg)

    if deal_type == 'cropping':
        w, h = img.size
        if 'x' in arg.lower():
            tw_s, th_s = arg.lower().split('x', 1)
            tw, th = _int(tw_s, 'cropping'), _int(th_s, 'cropping')
        else:
            try:
                ratio = float(arg or '1.0')
            except ValueError:
                raise ValueError('cropping 的 deal_arg 期望 WxH 或比例(0-1]，当前: %r' % arg)
            tw, th = int(w * ratio), int(h * ratio)
        if not (0 < tw <= w and 0 < th <= h):
            raise ValueError('cropping 尺寸越界: %dx%d 超出 %dx%d' % (tw, th, w, h))
        anchor = kwargs.get('anchor', 'center')
        if anchor == 'center':
            left, top = (w - tw) // 2, (h - th) // 2
        elif anchor == 'random':
            left, top = random.randint(0, w - tw), random.randint(0, h - th)
        else:
            raise ValueError('cropping 的 anchor 期望 center/random，当前: %r' % anchor)
        return img.crop((left, top, left + tw, top + th))

    if deal_type == 'augmentation':
        kind = arg
        if kind == 'flip':
            direction = kwargs.get('direction', 'horizontal')
            if direction == 'horizontal':
                return img.transpose(Image.FLIP_LEFT_RIGHT)
            if direction == 'vertical':
                return img.transpose(Image.FLIP_TOP_BOTTOM)
            raise ValueError('flip 的 direction 期望 horizontal/vertical，当前: %r' % direction)
        if kind == 'rotate':
            degree = _float(kwargs.get('degree', '90'), 'degree')
            return img.rotate(degree)
        if kind == 'brightness':
            factor = _float(kwargs.get('factor', '1.0'), 'factor')
            return ImageEnhance.Brightness(img).enhance(factor)
        raise ValueError('augmentation 暂不支持类型 %r（可用 flip/rotate/brightness）' % kind)

    raise ValueError('未支持的 deal_type %r' % deal_type)


def main(argv=None):
    parser = argparse.ArgumentParser(description='vision-process 图像批处理')
    parser.add_argument('--input_dir', required=True, help='输入图像目录（递归）')
    parser.add_argument('--save_dir', required=True, help='输出目录（保持相对目录结构）')
    parser.add_argument('--deal_type', required=True,
                        choices=['blur', 'resize', 'normalize', 'equalize', 'cvtcolor', 'cropping', 'augmentation'],
                        help='处理类型')
    parser.add_argument('--deal_arg', default='', help='一级参数（语义随 deal_type，见 README 参数表）')
    parser.add_argument('--deal_kwarg', default='', help='二级参数 k=v,k=v')
    args = parser.parse_args(argv)

    kwargs = parse_kwarg(args.deal_kwarg)
    # 守卫：save_dir 不得等于或位于 input_dir 内（防就地覆盖原始数据 / 产物被二次处理）
    in_real = os.path.realpath(args.input_dir)
    out_real = os.path.realpath(args.save_dir)
    if out_real == in_real or out_real.startswith(in_real + os.sep):
        raise ValueError('save_dir 不得等于或位于 input_dir 内（防覆盖原始数据/二次处理）: %s' % args.save_dir)
    images = iter_images(args.input_dir)
    for src in images:
        rel = os.path.relpath(src, args.input_dir)
        dst = os.path.join(args.save_dir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        img = Image.open(src)
        result = apply_deal(img, args.deal_type, args.deal_arg, kwargs)
        result.save(dst)
    print('deal_type=%s 共处理 %d 张图像 → %s' % (args.deal_type, len(images), args.save_dir))
    return 0


if __name__ == '__main__':
    sys.exit(main())
