# -*- coding: utf-8 -*-
"""音频数据集质量评估（audio-dataset-eval.py）。

递归扫描目录评估音频质量并生成报告/明细 CSV/可视化图表。
统计分组（对齐官方 05-任务模板/07-多媒体CV语音.md 评估节）：
duration_stats / audio_quality_stats / snr_dynamics_stats / spectral_stats / audio_features_stats。
特征提取使用 librosa（ISC），响度使用 pyloudnorm（MIT），绘图使用 matplotlib（PSF）。
"""
import argparse
import json
import os
import shutil
import sys

import numpy as np

import audio_common as ac


def build_parser():
    parser = argparse.ArgumentParser('音频数据集质量评估')
    parser.add_argument('--scan-dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/voice-process/LibriSpeech',
                        help='音频目录（递归扫描）')
    parser.add_argument('--sr', type=str, default='16000',
                        help='重采样采样率；none/None 表示保持原采样率')
    parser.add_argument('--output-dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/voice-process/result',
                        help='输出目录（已存在会先清空）')
    parser.add_argument('--audio-ext', type=str, default='flac,wav,mp3,m4a',
                        help='支持后缀，逗号分隔，不含点')
    parser.add_argument('--clip-threshold', type=float, default=0.999,
                        help='削波判定振幅阈值(0-1)')
    return parser


def parse_sr(raw):
    """采样率参数解析：'none'/'None'/空 → None（保持原采样率）；否则正整数。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if text.lower() in ('', 'none', 'null'):
        return None
    try:
        value = int(text)
    except ValueError:
        raise ValueError('--sr 期望正整数或 none，当前: %r' % raw)
    if value <= 0:
        raise ValueError('--sr 必须为正整数，当前: %r' % raw)
    return value


def base_metrics(y, sr, clip_threshold=0.999):
    """纯 numpy 基础质量指标。"""
    array = np.asarray(y, dtype=np.float32)
    if array.size == 0:
        raise ValueError('音频为空，无法评估')
    duration = len(array) / float(sr)
    peak_value = ac.peak(array)
    rms_value = ac.rms(array)
    noise_floor_db = float(np.percentile(ac.frame_rms_db(array), 10))
    dynamic_range_db = max(0.0, ac.linear_to_db(peak_value) - noise_floor_db)
    crest_factor = peak_value / rms_value if rms_value > 1e-12 else 0.0
    return {
        'duration': round(duration, 4),
        'peak': round(peak_value, 6),
        'rms': round(rms_value, 6),
        'clipping_ratio': round(ac.clipping_ratio(array, threshold=clip_threshold), 6),
        'snr_db': round(ac.estimate_snr_db(array), 4),
        'dynamic_range_db': round(dynamic_range_db, 4),
        'silence_ratio': round(ac.silence_ratio(array), 6),
        'crest_factor': round(crest_factor, 4),
    }


def spectral_and_loudness_metrics(y, sr):
    """librosa 频谱特征 + pyloudnorm 响度（重依赖惰性导入）。"""
    import librosa
    import pyloudnorm as pyln
    array = np.asarray(y, dtype=np.float32)
    magnitude = np.abs(librosa.stft(array))
    centroid = float(np.mean(librosa.feature.spectral_centroid(S=magnitude, sr=sr)))
    bandwidth = float(np.mean(librosa.feature.spectral_bandwidth(S=magnitude, sr=sr)))
    rolloff = float(np.mean(librosa.feature.spectral_rolloff(S=magnitude, sr=sr)))
    flatness = float(np.mean(librosa.feature.spectral_flatness(S=magnitude)))
    contrast = float(np.mean(librosa.feature.spectral_contrast(S=magnitude, sr=sr)))
    zcr = float(np.mean(librosa.feature.zero_crossing_rate(array)))
    mfcc = librosa.feature.mfcc(y=array, sr=sr)
    mfcc_var = float(np.mean(np.var(mfcc, axis=1)))
    chroma = librosa.feature.chroma_stft(S=magnitude, sr=sr)
    chroma_std = float(np.mean(np.std(chroma, axis=1)))
    meter = pyln.Meter(int(sr))
    loudness = float(meter.integrated_loudness(array.astype(np.float64)))
    return {
        'spectral_centroid': round(centroid, 4),
        'spectral_bandwidth': round(bandwidth, 4),
        'spectral_rolloff': round(rolloff, 4),
        'spectral_flatness': round(flatness, 8),
        'spectral_contrast': round(contrast, 4),
        'zero_crossing_rate': round(zcr, 6),
        'mfcc_var': round(mfcc_var, 4),
        'chroma_std': round(chroma_std, 6),
        'loudness_lufs': round(loudness, 4),
    }


def compute_metrics(y, sr, clip_threshold=0.999, spectral_fn=None):
    """单条音频完整指标 = 基础指标 + 频谱/响度指标。"""
    metrics = base_metrics(y, sr, clip_threshold)
    extra = (spectral_fn or spectral_and_loudness_metrics)(y, sr)
    metrics.update(extra)
    return metrics


METRIC_FIELDS = [
    'rel_path', 'sr', 'duration', 'peak', 'rms', 'clipping_ratio', 'snr_db',
    'dynamic_range_db', 'silence_ratio', 'crest_factor', 'loudness_lufs',
    'spectral_centroid', 'spectral_bandwidth', 'spectral_rolloff', 'spectral_flatness',
    'spectral_contrast', 'zero_crossing_rate', 'mfcc_var', 'chroma_std',
]
PLOT_FIELDS = ('duration', 'peak', 'rms', 'snr_db', 'spectral_centroid')


def plot_histograms(records, plots_dir):
    """对各主要指标生成直方图 PNG；返回生成文件列表。"""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    os.makedirs(plots_dir, exist_ok=True)
    outputs = []
    for field in PLOT_FIELDS:
        values = [float(record[field]) for record in records if field in record]
        if not values:
            continue
        path = os.path.join(plots_dir, '%s_hist.png' % field)
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.hist(values, bins=min(30, max(5, len(values))))
        ax.set_title(field)
        ax.set_xlabel(field)
        ax.set_ylabel('count')
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)
        outputs.append(path)
    return outputs


def run_eval(args, read_fn=None, spectral_fn=None, plot_fn=None):
    """扫描评估并写 report/CSV/plots；返回报告 dict。"""
    sr_target = parse_sr(args.sr)
    if not (0 < float(args.clip_threshold) <= 1.0):
        raise ValueError('--clip-threshold 必须在 (0,1] 内')
    exts = ac.parse_exts(args.audio_ext)
    files = ac.find_audio_files(args.scan_dir, exts)
    if os.path.exists(args.output_dir):
        shutil.rmtree(args.output_dir)
    os.makedirs(args.output_dir, exist_ok=True)
    reader = read_fn or ac.read_audio
    records = []
    for path in files:
        rel_path = os.path.relpath(path, args.scan_dir)
        y, sr = reader(path, sr=sr_target)
        metrics = compute_metrics(y, sr, args.clip_threshold, spectral_fn=spectral_fn)
        record = {'rel_path': rel_path, 'sr': int(sr)}
        record.update(metrics)
        records.append(record)
    report = ac.aggregate_report(records)
    report['meta'] = {
        'scan_dir': args.scan_dir,
        'num_files': len(records),
        'sr': sr_target,
        'audio_ext': list(exts),
        'clip_threshold': float(args.clip_threshold),
    }
    report_path = os.path.join(args.output_dir, 'audio_eval_report.json')
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    ac.write_csv(os.path.join(args.output_dir, 'audio_eval_metrics.csv'), METRIC_FIELDS, records)
    plot_impl = plot_fn or plot_histograms
    report['plots'] = plot_impl(records, os.path.join(args.output_dir, 'plots'))
    report['report_path'] = report_path
    return report


def main(argv=None):
    args = build_parser().parse_args(argv)
    report = run_eval(args)
    print('音频评估完成：%d 条，报告 %s' % (report['meta']['num_files'], report['report_path']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
