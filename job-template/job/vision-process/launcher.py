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


def _int(value, what):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError('deal_type=%s 的 deal_arg 期望整数，当前: %r' % (what, value))


def apply_deal(img, deal_type, deal_arg, kwargs):
    """单图处理。deal_arg 语义随 deal_type 变（见 README 参数表）；非法值显式报错。"""
    arg = (deal_arg or '').strip()

    if deal_type == 'blur':
        diameter = _int(arg or '5', 'blur')
        return img.filter(ImageFilter.GaussianBlur(radius=max(1, diameter) / 2.0))

    if deal_type == 'resize':
        w, h = img.size
        keep_ratio = (kwargs.get('keep_ratio', 'false').lower() == 'true')
        if 'x' in arg.lower():
            tw_s, th_s = arg.lower().split('x', 1)
            tw, th = _int(tw_s, 'resize'), _int(th_s, 'resize')
            if keep_ratio:
                scale = min(tw / w, th / h)
                return img.resize((max(1, int(w * scale)), max(1, int(h * scale))))
            return img.resize((tw, th))
        short = _int(arg or '640', 'resize')
        if w <= h:
            return img.resize((short, max(1, int(h * short / w))))
        return img.resize((max(1, int(w * short / h)), short))

    if deal_type == 'normalize':
        # 值域线性拉伸到 [0,255]（deal_arg 为目标上限占位，当前固定 255）；per_channel 逐通道
        arr = np.asarray(img).astype(np.float32)
        per_channel = (kwargs.get('per_channel', 'true').lower() == 'true')
        axes = (0, 1) if per_channel and arr.ndim == 3 else ()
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
        if space == 'hsv':
            return img.convert('HSV')
        raise ValueError('cvtcolor 暂不支持色彩空间 %r（PNG/JPG 无 BGR 类容器，可用 gray/rgb/hsv）' % arg)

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
            degree = float(kwargs.get('degree', '90'))
            return img.rotate(degree)
        if kind == 'brightness':
            factor = float(kwargs.get('factor', '1.0'))
            return ImageEnhance.Brightness(img).enhance(factor)
        raise ValueError('augmentation 暂不支持类型 %r（可用 flip/rotate/brightness）' % kind)

    raise ValueError('未支持的 deal_type %r（可用 blur/resize/normalize/equalize/cvtcolor/cropping/augmentation）' % deal_type)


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
