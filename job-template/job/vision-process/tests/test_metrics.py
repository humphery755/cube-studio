"""S1 vision-process 图片质量评估测试：基础指标/全参考/近似重复。

运行：cd job-template && PYTHONPATH=job/vision-process ../.venv/bin/python -m unittest discover -s job/vision-process/tests
"""
import importlib.util
import os
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(os.path.dirname(HERE), 'image-data-check.py')
_spec = importlib.util.spec_from_file_location('image_data_check', MODULE_PATH)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def _gradient(w=32, h=24):
    xs = np.linspace(0, 255, w, dtype=np.uint8)
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :, 0] = xs
    arr[:, :, 1] = 255 - xs
    arr[:, :, 2] = 128
    return Image.fromarray(arr, 'RGB')


def _flat(value=120, w=16, h=16):
    return Image.fromarray(np.full((h, w, 3), value, dtype=np.uint8), 'RGB')


class BasicMetricsTest(unittest.TestCase):
    def test_flat_image_zero_entropy_and_contrast(self):
        m = check.basic_metrics(_flat(120))
        self.assertAlmostEqual(m['entropy'], 0.0, places=6)
        self.assertAlmostEqual(m['contrast'], 0.0, places=6)
        self.assertAlmostEqual(m['brightness_mean'], 120.0, places=3)
        self.assertEqual((m['img_w'], m['img_h']), (16, 16))
        self.assertAlmostEqual(m['aspect'], 1.0, places=6)

    def test_blur_lowers_sharpness(self):
        sharp = check.basic_metrics(_gradient())['blur_metric']
        blurred = check.basic_metrics(_gradient().filter(ImageFilter.GaussianBlur(3)))['blur_metric']
        self.assertLess(blurred, sharp)

    def test_over_under_exposure_ratios(self):
        arr = np.full((8, 8, 3), 128, dtype=np.uint8)  # 中间值不计入过曝/欠曝
        arr[:4] = 255  # 半幅过曝
        arr[4:6] = 5   # 四分之一欠曝
        m = check.basic_metrics(Image.fromarray(arr, 'RGB'))
        self.assertAlmostEqual(m['overexposed_ratio'], 0.5, places=2)
        self.assertAlmostEqual(m['underexposed_ratio'], 0.25, places=2)

    def test_rgb_means_and_edge_density(self):
        m = check.basic_metrics(_gradient())
        self.assertAlmostEqual(m['b_mean'], 128.0, places=3)
        self.assertLessEqual(m['edge_density'], 1.0)
        # 缓渐变无硬边：edge_density=0 是正确语义
        self.assertEqual(m['edge_density'], 0.0)
        # 硬边图（半黑半白）：边缘占比显著大于 0
        hard = np.zeros((16, 16, 3), dtype=np.uint8)
        hard[:, 8:] = 255
        m_hard = check.basic_metrics(Image.fromarray(hard, 'RGB'))
        self.assertGreater(m_hard['edge_density'], 0.05)


class FullReferenceTest(unittest.TestCase):
    def test_psnr_identical_is_inf(self):
        arr = np.asarray(_gradient(), dtype=np.float64)
        self.assertEqual(check.psnr(arr, arr), float('inf'))

    def test_psnr_decreases_with_noise(self):
        base = np.asarray(_gradient(), dtype=np.float64)
        rng = np.random.default_rng(7)
        low = np.clip(base + rng.normal(0, 5, base.shape), 0, 255)
        high = np.clip(base + rng.normal(0, 40, base.shape), 0, 255)
        self.assertGreater(check.psnr(base, low), check.psnr(base, high))

    def test_ssim_identical_is_one(self):
        arr = np.asarray(_gradient().convert('L'), dtype=np.float64)
        self.assertAlmostEqual(check.ssim(arr, arr), 1.0, places=6)

    def test_ssim_drops_with_noise(self):
        base = np.asarray(_gradient().convert('L'), dtype=np.float64)
        rng = np.random.default_rng(11)
        noisy = np.clip(base + rng.normal(0, 30, base.shape), 0, 255)
        self.assertLess(check.ssim(base, noisy), 1.0)

    def test_ssim_handles_small_image_below_window(self):
        tiny = np.asarray(_flat(90, 5, 5).convert('L'), dtype=np.float64)
        self.assertAlmostEqual(check.ssim(tiny, tiny), 1.0, places=6)


class HashDupTest(unittest.TestCase):
    def test_identical_images_hamming_zero(self):
        a = check.ahash(_gradient())
        b = check.ahash(_gradient())
        self.assertEqual(check.hamming(a, b), 0)

    def test_different_images_hamming_gt_threshold(self):
        a = check.ahash(_flat(0))
        b = check.ahash(_gradient())
        self.assertGreater(check.hamming(a, b), 5)


class NoImagesTest(unittest.TestCase):
    def test_empty_dir_raises(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError, '未找到'):
                check.collect_images(d)


class EdgeOrientationTest(unittest.TestCase):
    """I9：两轴梯度幅值——水平硬边必须检出（单轴 sobel 对其失明）。"""

    def test_horizontal_edge_detected(self):
        hard = np.zeros((16, 16, 3), dtype=np.uint8)
        hard[8:, :] = 255
        m = check.basic_metrics(Image.fromarray(hard, 'RGB'))
        self.assertGreater(m['edge_density'], 0.05)


class HighBitDepthTest(unittest.TestCase):
    """I11：高位深（I;16）显式拒绝——convert('L') 会静默截断产出失真报告。"""

    def test_16bit_rejected(self):
        arr = (np.arange(16 * 16, dtype=np.uint16).reshape(16, 16) * 100)
        with self.assertRaisesRegex(ValueError, '位深'):
            check.basic_metrics(Image.fromarray(arr))


class PixelLimitTest(unittest.TestCase):
    """I10：单图像素数上限（防图像炸弹）。"""

    def test_oversized_image_rejected(self):
        with mock.patch.object(check, 'MAX_PIXELS', 10):
            with self.assertRaisesRegex(ValueError, '像素'):
                check.basic_metrics(_gradient(32, 24))


if __name__ == '__main__':
    unittest.main()
