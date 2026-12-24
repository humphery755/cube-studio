"""S-B 集成验收：vision-process 本地真跑（7 种处理 + 质量评估三件套）；model_convert 记档。

运行：.venv/bin/python tests/vision_process_check.py
（纯算子集成，不依赖平台 DB/k8s；model_convert 真跑需 torch 环境或镜像，脚本探测后记 SKIP）
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOB = os.path.join(ROOT, 'job-template', 'job', 'vision-process')
PY = sys.executable
IMAGE_COUNT = 20

results = []


def check(name, fn):
    try:
        detail = fn()
        if isinstance(detail, str) and detail.startswith('SKIP:'):
            results.append((name, 'SKIP', detail))
        else:
            results.append((name, 'PASS', detail or ''))
    except AssertionError as e:
        results.append((name, 'FAIL', str(e)))
    except Exception:
        results.append((name, 'ERROR', traceback.format_exc()))


def make_images(d):
    """20 张合成图：渐变×12、纯色×3、模糊×3、重复对（与某张完全相同）×2。"""
    xs = np.linspace(0, 255, 64, dtype=np.uint8)
    paths = []
    for i in range(12):
        arr = np.zeros((48, 64, 3), dtype=np.uint8)
        arr[:, :, 0] = np.roll(xs, i * 3)
        arr[:, :, 1] = 255 - xs
        arr[:, :, 2] = (i * 20) % 256
        p = os.path.join(d, 'grad_%02d.png' % i)
        Image.fromarray(arr, 'RGB').save(p)
        paths.append(p)
    for i, v in enumerate((0, 128, 255)):
        p = os.path.join(d, 'flat_%d.png' % i)
        Image.fromarray(np.full((32, 32, 3), v, dtype=np.uint8), 'RGB').save(p)
        paths.append(p)
    for i in range(3):
        base = Image.open(paths[i]).filter(ImageFilter.GaussianBlur(4))
        p = os.path.join(d, 'blur_%d.png' % i)
        base.save(p)
        paths.append(p)
    for i in range(2):
        p = os.path.join(d, 'dup_%d.png' % i)
        shutil.copyfile(paths[0], p)  # 与 grad_00 完全相同 → aHash 重复对
        paths.append(p)
    assert len(paths) == IMAGE_COUNT
    return paths


def run_launcher(deal, deal_arg, kwarg, in_dir, out_dir):
    cmd = [PY, os.path.join(JOB, 'launcher.py'), '--input_dir', in_dir, '--save_dir', out_dir,
           '--deal_type', deal, '--deal_arg', deal_arg]
    if kwarg:
        cmd += ['--deal_kwarg', kwarg]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, 'launcher %s 失败: %s' % (deal, result.stderr[-400:])
    produced = [os.path.join(r, f) for r, _d, fs in os.walk(out_dir) for f in fs]
    assert len(produced) == IMAGE_COUNT, 'deal=%s 产出 %d 张，期望 %d' % (deal, len(produced), IMAGE_COUNT)
    for p in produced[:3]:
        Image.open(p).verify()
    return len(produced)


def scenario_deals():
    with tempfile.TemporaryDirectory() as tmp:
        in_dir = os.path.join(tmp, 'in')
        os.makedirs(in_dir)
        make_images(in_dir)
        specs = [
            ('blur', '5', ''), ('resize', '32', ''), ('normalize', '255', ''),
            ('equalize', '', ''), ('cvtcolor', 'gray', ''),
            ('cropping', '0.5', 'anchor=center'), ('augmentation', 'flip', 'direction=horizontal'),
        ]
        for deal, arg, kwarg in specs:
            out = os.path.join(tmp, 'out_%s' % deal)
            run_launcher(deal, arg, kwarg, in_dir, out)
        # 空目录显式失败（非 0 退出）
        empty = os.path.join(tmp, 'empty')
        os.makedirs(empty)
        r = subprocess.run([PY, os.path.join(JOB, 'launcher.py'), '--input_dir', empty,
                            '--save_dir', os.path.join(tmp, 'o'), '--deal_type', 'blur'],
                           capture_output=True, text=True)
        assert r.returncode != 0, '空输入目录应非 0 退出'
        return '7 种 deal_type 各产出 %d 张；空目录显式失败' % IMAGE_COUNT


def scenario_quality_check():
    with tempfile.TemporaryDirectory() as tmp:
        in_dir = os.path.join(tmp, 'in')
        os.makedirs(in_dir)
        paths = make_images(in_dir)
        out_dir = os.path.join(tmp, 'report')
        cmd = [PY, os.path.join(JOB, 'image-data-check.py'), '--images', in_dir,
               '--reference', paths[0], '--output', out_dir, '--hash-dup', 'true', '--plots', 'true']
        r = subprocess.run(cmd, capture_output=True, text=True)
        assert r.returncode == 0, 'image-data-check 失败: %s' % r.stderr[-400:]

        report_path = os.path.join(out_dir, 'quality_report.json')
        csv_path = os.path.join(out_dir, 'quality_metrics.csv')
        plots_dir = os.path.join(out_dir, 'plots')
        assert os.path.exists(report_path) and os.path.exists(csv_path) and os.path.isdir(plots_dir), '三件套缺失'

        report = json.load(open(report_path, encoding='utf-8'))
        assert report['images'] == IMAGE_COUNT, report['images']
        assert report['duplicates'], 'aHash 重复检测未产出重复组'
        assert 'grad_00.png' in report['duplicates'][0], report['duplicates']
        first = report['metrics'][0]
        for key in ('img_w', 'brightness_mean', 'blur_metric', 'contrast', 'entropy',
                    'r_mean', 'edge_density', 'psnr', 'ssim'):
            assert key in first, '指标缺列: %s' % key

        with open(csv_path, encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == IMAGE_COUNT, len(rows)
        assert 'image' in rows[0] and 'ssim' in rows[0], rows[0].keys()

        plots = [p for p in os.listdir(plots_dir) if p.endswith('.png')]
        assert len(plots) >= 10, '图表数量不足: %d' % len(plots)
        return '报告 %d 图/%d 重复组；CSV %d 行；plots %d 张' % (
            report['images'], len(report['duplicates']), len(rows), len(plots))


def scenario_model_convert():
    try:
        import torch  # noqa: F401
    except ImportError:
        return 'SKIP: 宿主机无 torch（真跑需构建镜像或装 torch 环境；命令形态与退出码 2 已由单测锚定）'
    # torch 可用时的真跑留后续（需权重文件与 GPU 可选 engine）
    return 'SKIP: torch 可用但缺示例权重，镜像内真跑留后续'


def main():
    check('L1 图像批处理 7 种 deal_type 真跑', scenario_deals)
    check('L2 质量评估三件套真跑', scenario_quality_check)
    check('L3 model_convert 真跑（探测）', scenario_model_convert)
    print()
    passed = sum(1 for _, s, _ in results if s == 'PASS')
    skipped = sum(1 for _, s, _ in results if s == 'SKIP')
    failed = sum(1 for _, s, _ in results if s not in ('PASS', 'SKIP'))
    for name, status, detail in results:
        print('%-6s %s%s' % (status, name, ('  — %s' % detail) if detail else ''))
    print('\n结果: %d 通过 / %d 跳过 / %d 失败' % (passed, skipped, failed))
    sys.exit(1 if any(s in ('FAIL', 'ERROR') for _, s, _ in results) else 0)


if __name__ == '__main__':
    main()
