"""S1 vision-process launcher 测试：7 种 deal_type 与参数解析。

运行：cd job-template && PYTHONPATH=job/vision-process ../.venv/bin/python -m unittest discover -s job/vision-process/tests
"""
import os
import tempfile
import unittest

import numpy as np
from PIL import Image

import launcher


def _gradient(w=32, h=24):
    """合成 RGB 渐变图（确定性，无外部素材）。"""
    xs = np.linspace(0, 255, w, dtype=np.uint8)
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :, 0] = xs
    arr[:, :, 1] = 255 - xs
    arr[:, :, 2] = 128
    return Image.fromarray(arr, 'RGB')


class ParseKwargTest(unittest.TestCase):
    def test_valid_pairs(self):
        self.assertEqual(launcher.parse_kwarg('sigma=1.5,keep_ratio=false'),
                         {'sigma': '1.5', 'keep_ratio': 'false'})

    def test_empty_is_empty_dict(self):
        self.assertEqual(launcher.parse_kwarg(''), {})
        self.assertEqual(launcher.parse_kwarg(None), {})

    def test_malformed_rejected(self):
        for bad in ('sigma', 'sigma=', '=1'):
            with self.assertRaises(ValueError, msg=bad):
                launcher.parse_kwarg(bad)


class ApplyDealTest(unittest.TestCase):
    def test_blur_reduces_detail(self):
        img = _gradient()
        out = launcher.apply_deal(img, 'blur', '5', {})
        a, b = np.asarray(img, dtype=float), np.asarray(out, dtype=float)
        self.assertEqual(out.size, img.size)
        self.assertLess(np.abs(np.diff(b, axis=1)).mean(), np.abs(np.diff(a, axis=1)).mean())

    def test_resize_by_short_side(self):
        # deal_arg=int 为目标短边（保持比例）：64x32 短边 32→16 得 (32,16)
        out = launcher.apply_deal(_gradient(64, 32), 'resize', '16', {})
        self.assertEqual(out.size, (32, 16))

    def test_resize_explicit_wxh(self):
        out = launcher.apply_deal(_gradient(), 'resize', '10x20', {})
        self.assertEqual(out.size, (10, 20))

    def test_normalize_stretches_range(self):
        img = Image.fromarray(np.full((8, 8, 3), 100, dtype=np.uint8), 'RGB')
        img.putpixel((0, 0), (60, 60, 60))
        out = launcher.apply_deal(img, 'normalize', '255', {})
        arr = np.asarray(out)
        self.assertEqual(arr.max(), 255)
        self.assertEqual(arr.min(), 0)

    def test_equalize_flattens_histogram(self):
        img = Image.fromarray(np.tile(np.arange(32, dtype=np.uint8), (8, 1)))  # L 模式
        out = launcher.apply_deal(img, 'equalize', '', {})
        hist = np.asarray(out.convert('L')).ravel()
        self.assertGreater(len(np.unique(hist)), 20)

    def test_cvtcolor_gray_gives_mode_l(self):
        out = launcher.apply_deal(_gradient(), 'cvtcolor', 'gray', {})
        self.assertEqual(out.mode, 'L')

    def test_cvtcolor_unsupported_space_rejected(self):
        with self.assertRaisesRegex(ValueError, 'bgr'):
            launcher.apply_deal(_gradient(), 'cvtcolor', 'bgr', {})

    def test_cropping_by_size(self):
        out = launcher.apply_deal(_gradient(40, 30), 'cropping', '20x10', {'anchor': 'center'})
        self.assertEqual(out.size, (20, 10))

    def test_cropping_by_ratio(self):
        out = launcher.apply_deal(_gradient(40, 30), 'cropping', '0.5', {})
        self.assertEqual(out.size, (20, 15))

    def test_augmentation_flip_mirrors(self):
        img = _gradient(8, 8)
        out = launcher.apply_deal(img, 'augmentation', 'flip', {'direction': 'horizontal'})
        self.assertTrue(np.array_equal(np.asarray(out), np.asarray(img)[:, ::-1]))

    def test_augmentation_rotate(self):
        out = launcher.apply_deal(_gradient(20, 20), 'augmentation', 'rotate', {'degree': '90'})
        self.assertEqual(out.size, (20, 20))

    def test_augmentation_brightness(self):
        img = Image.fromarray(np.full((8, 8, 3), 100, dtype=np.uint8), 'RGB')
        out = launcher.apply_deal(img, 'augmentation', 'brightness', {'factor': '2'})
        self.assertGreater(np.asarray(out).mean(), np.asarray(img).mean())

    def test_augmentation_unknown_type_rejected(self):
        with self.assertRaisesRegex(ValueError, 'shear'):
            launcher.apply_deal(_gradient(), 'augmentation', 'shear', {})

    def test_unknown_deal_type_rejected(self):
        with self.assertRaisesRegex(ValueError, 'nope'):
            launcher.apply_deal(_gradient(), 'nope', '', {})

    def test_resize_bad_arg_message(self):
        with self.assertRaisesRegex(ValueError, 'resize'):
            launcher.apply_deal(_gradient(), 'resize', 'abc', {})


class IterImagesTest(unittest.TestCase):
    def test_recursive_filtered_sorted(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'sub'))
            for rel in ('b.jpg', 'a.png', 'sub/c.jpeg', 'note.txt'):
                path = os.path.join(d, rel)
                if rel.endswith('.txt'):
                    open(path, 'w').write('x')
                else:
                    _gradient(4, 4).save(path)
            found = [os.path.relpath(p, d) for p in launcher.iter_images(d)]
            self.assertEqual(found, ['a.png', 'b.jpg', os.path.join('sub', 'c.jpeg')])

    def test_empty_dir_raises(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError, '未找到'):
                launcher.iter_images(d)


class NormalizeEdgeTest(unittest.TestCase):
    """C1：灰度图与 per_channel=false 不得输出全黑（np.min(axis=()) 不归约）。"""

    def test_grayscale_image_not_black(self):
        arr = np.tile(np.arange(32, dtype=np.uint8), (8, 1))
        out = launcher.apply_deal(Image.fromarray(arr), 'normalize', '255', {})
        o = np.asarray(out)
        self.assertLess(int(o.min()), int(o.max()))

    def test_per_channel_false_not_black(self):
        out = launcher.apply_deal(_gradient(), 'normalize', '255', {'per_channel': 'false'})
        o = np.asarray(out)
        self.assertLess(int(o.min()), int(o.max()))


class KwargValidationTest(unittest.TestCase):
    """I6/I7：未知键、非法布尔/浮点值显式报错（不静默忽略）。"""

    def test_unknown_key_rejected(self):
        with self.assertRaisesRegex(ValueError, 'foo'):
            launcher.apply_deal(_gradient(), 'cropping', '0.5', {'foo': 'bar'})

    def test_invalid_bool_rejected(self):
        with self.assertRaisesRegex(ValueError, 'keep_ratio'):
            launcher.apply_deal(_gradient(), 'resize', '10x10', {'keep_ratio': 'maybe'})

    def test_invalid_float_rejected_with_key(self):
        with self.assertRaisesRegex(ValueError, 'degree'):
            launcher.apply_deal(_gradient(), 'augmentation', 'rotate', {'degree': 'abc'})
        with self.assertRaisesRegex(ValueError, 'factor'):
            launcher.apply_deal(_gradient(), 'augmentation', 'brightness', {'factor': 'abc'})

    def test_blur_sigma_validated(self):
        with self.assertRaisesRegex(ValueError, 'sigma'):
            launcher.apply_deal(_gradient(), 'blur', '5', {'sigma': 'abc'})


class CvtcolorHsvTest(unittest.TestCase):
    """I8：HSV 无图像容器，显式拒绝（与 bgr 同理）。"""

    def test_hsv_rejected(self):
        with self.assertRaisesRegex(ValueError, 'hsv'):
            launcher.apply_deal(_gradient(), 'cvtcolor', 'hsv', {})


class SizeLimitTest(unittest.TestCase):
    """I10：输出尺寸上限（防内存炸弹）。"""

    def test_resize_beyond_limit_rejected(self):
        with self.assertRaisesRegex(ValueError, '上限'):
            launcher.apply_deal(_gradient(), 'resize', '20000x20000', {})


class SaveDirGuardTest(unittest.TestCase):
    """C2：save_dir 等于或嵌在 input_dir 内 → 拒绝（防就地覆盖原始数据/二次处理）。"""

    def test_same_dir_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            _gradient(4, 4).save(os.path.join(d, 'a.png'))
            with self.assertRaisesRegex(ValueError, 'save_dir'):
                launcher.main(['--input_dir', d, '--save_dir', d, '--deal_type', 'blur'])

    def test_nested_save_dir_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            _gradient(4, 4).save(os.path.join(d, 'a.png'))
            with self.assertRaisesRegex(ValueError, 'save_dir'):
                launcher.main(['--input_dir', d, '--save_dir', os.path.join(d, 'out'), '--deal_type', 'blur'])


if __name__ == '__main__':
    unittest.main()
