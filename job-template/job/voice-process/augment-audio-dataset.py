# -*- coding: utf-8 -*-
"""音频数据集随机增强（augment-audio-dataset.py）。

11 种随机增强（对齐官方 05-任务模板/07-多媒体CV语音.md 增强节）：
随机增益±6dB、时间平移±0.2s、高斯噪声 SNR10-25dB、混响 RT60 0.15-0.6s、
时间拉伸 0.9-1.1x、音高±2 半音、动态压缩、频谱遮蔽 SpecAugment、带宽限制、
背景噪声、随机削波。输出 16-bit PCM WAV（扁平化到输出目录），
命名 `{原始路径}_aug{序号}.wav`，写 `output_dir/metadata_aug.csv`。

上游库：librosa（ISC）时间拉伸/音高/STFT，numpy/scipy DSP，soundfile（BSD）读写。
"""
import argparse
import os
import sys
import time

import numpy as np

import audio_common as ac

AUGMENTATIONS = (
    'gain', 'time_shift', 'gaussian_noise', 'reverb', 'time_stretch',
    'pitch_shift', 'dynamic_compress', 'spec_mask', 'band_limit',
    'background_noise', 'random_clip',
)
METADATA_FIELDS = ['rel_path', 'out_path', 'sr', 'duration', 'aug_id', 'status', 'message']


def build_parser():
    parser = argparse.ArgumentParser('音频数据集随机增强')
    parser.add_argument('--input_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/voice-process/LibriSpeech',
                        help='输入音频目录（递归扫描）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/voice-process/augmented',
                        help='输出目录（扁平化）')
    parser.add_argument('--num_aug', type=int, default=2,
                        help='每条音频生成的增强样本数（推荐 2-5）')
    parser.add_argument('--seed', type=int, default=0,
                        help='随机种子（0=用系统时间）')
    return parser


def resolve_seed(seed):
    """seed=0 用系统时间生成非零种子；否则原样返回。"""
    if int(seed) == 0:
        return int(time.time() * 1000) % (2 ** 31 - 1) or 1
    return int(seed)


def apply_gain(y, db):
    """随机增益：y * 10^(db/20)。"""
    return (np.asarray(y, dtype=np.float32) * ac.db_to_linear(db)).astype(np.float32)


def time_shift(y, sr, seconds):
    """时间平移（补零截断，保持长度不变）。"""
    array = np.asarray(y, dtype=np.float32)
    shift = int(round(float(seconds) * sr))
    if shift == 0 or array.size == 0:
        return array.copy()
    if abs(shift) >= array.size:
        return np.zeros_like(array)
    if shift > 0:
        return np.concatenate([np.zeros(shift, dtype=np.float32), array[:-shift]])
    return np.concatenate([array[-shift:], np.zeros(-shift, dtype=np.float32)])


def add_gaussian_noise(y, snr_db, rng):
    """按 SNR(dB) 叠加高斯白噪声（信号全零时原样返回）。"""
    array = np.asarray(y, dtype=np.float32)
    signal_power = float(np.mean(np.square(array, dtype=np.float64)))
    if signal_power <= 1e-12:
        return array.copy()
    noise_power = signal_power / (10.0 ** (float(snr_db) / 10.0))
    noise = rng.normal(0.0, np.sqrt(noise_power), size=array.shape).astype(np.float32)
    return (array + noise).astype(np.float32)


def add_reverb(y, sr, rt60, rng):
    """指数衰减噪声脉冲响应卷积模拟混响（RT60 秒；输出等长并按峰值安全缩放）。"""
    array = np.asarray(y, dtype=np.float32)
    if array.size == 0:
        return array.copy()
    length = max(1, int(float(rt60) * sr))
    t = np.arange(length, dtype=np.float64) / float(sr)
    decay = np.exp(-6.9078 * t / max(float(rt60), 1e-3))  # -60dB 衰减
    impulse = rng.normal(0.0, 1.0, size=length) * decay
    impulse[0] = 1.0
    impulse = impulse / max(float(np.sqrt(np.sum(impulse ** 2))), 1e-8)
    from scipy.signal import fftconvolve
    wet = fftconvolve(array, impulse, mode='full')[:array.size]
    return np.clip(wet, -1.0, 1.0).astype(np.float32)


def compress_dynamic(y, threshold_db=-20.0, ratio=4.0):
    """静态动态压缩：高于阈值的样点幅值按 ratio 压缩，低于阈值保持。"""
    if ratio < 1.0:
        raise ValueError('动态压缩 ratio 必须 >= 1，当前: %s' % ratio)
    array = np.asarray(y, dtype=np.float32)
    threshold = ac.db_to_linear(threshold_db)
    magnitude = np.abs(array)
    compressed = np.where(magnitude > threshold,
                          threshold + (magnitude - threshold) / float(ratio),
                          magnitude)
    return (np.sign(array) * compressed).astype(np.float32)


def bandlimit(y, sr, low_hz=None, high_hz=None, order=4):
    """带宽限制：低通/高通 Butterworth；截止频率越界显式报错。"""
    array = np.asarray(y, dtype=np.float32)
    nyquist = sr / 2.0
    from scipy.signal import butter, sosfilt
    if high_hz is not None:
        if not (0 < high_hz < nyquist):
            raise ValueError('低通截止频率需在 (0,%s) 内，当前: %s' % (nyquist, high_hz))
        sos = butter(order, high_hz / nyquist, btype='lowpass', output='sos')
        array = sosfilt(sos, array).astype(np.float32)
    if low_hz is not None:
        if not (0 < low_hz < nyquist):
            raise ValueError('高通截止频率需在 (0,%s) 内，当前: %s' % (nyquist, low_hz))
        sos = butter(order, low_hz / nyquist, btype='highpass', output='sos')
        array = sosfilt(sos, array).astype(np.float32)
    if low_hz is None and high_hz is None:
        raise ValueError('bandlimit 至少需要 low_hz 或 high_hz')
    return array


def add_background_noise(y, sr, rng, snr_db=None):
    """叠加低通背景噪声（默认随机 SNR 12-22dB）。"""
    array = np.asarray(y, dtype=np.float32)
    snr = rng.uniform(12.0, 22.0) if snr_db is None else float(snr_db)
    noise = rng.normal(0.0, 1.0, size=array.shape).astype(np.float32)
    noise = bandlimit(noise, sr, high_hz=min(1200.0, sr * 0.45))
    return _mix_with_noise(array, noise, snr)


def _mix_with_noise(y, noise, snr_db):
    array = np.asarray(y, dtype=np.float32)
    noise = np.asarray(noise, dtype=np.float32)
    signal_power = float(np.mean(np.square(array, dtype=np.float64)))
    noise_power = float(np.mean(np.square(noise, dtype=np.float64)))
    if signal_power <= 1e-12 or noise_power <= 1e-12:
        return array.copy()
    target_noise = signal_power / (10.0 ** (float(snr_db) / 10.0))
    scale = np.sqrt(target_noise / noise_power)
    return (array + noise * scale).astype(np.float32)


def random_clip(y, rng, gain_range=(1.5, 3.0)):
    """随机增益后硬削波到 [-1,1]。"""
    gain = rng.uniform(gain_range[0], gain_range[1])
    return np.clip(np.asarray(y, dtype=np.float32) * gain, -1.0, 1.0).astype(np.float32)


def _default_time_stretch(y, rate):
    import librosa
    return librosa.effects.time_stretch(y, rate=float(rate)).astype(np.float32)


def _default_pitch_shift(y, sr, semitones):
    import librosa
    return librosa.effects.pitch_shift(y, sr=int(sr), n_steps=float(semitones)).astype(np.float32)


def _default_spec_mask(y, sr, rng):
    """SpecAugment 频谱遮蔽：STFT 幅度谱随机置零一个频带与一个时间带后重建。"""
    import librosa
    stft = librosa.stft(y, n_fft=512, hop_length=128)
    magnitude, phase = np.abs(stft), np.angle(stft)
    n_freq, n_time = magnitude.shape
    f_width = min(n_freq, int(rng.integers(1, 9)))
    t_width = min(n_time, int(rng.integers(1, 17)))
    f_start = int(rng.integers(0, max(1, n_freq - f_width + 1)))
    t_start = int(rng.integers(0, max(1, n_time - t_width + 1)))
    magnitude[f_start:f_start + f_width, :] = 0.0
    magnitude[:, t_start:t_start + t_width] = 0.0
    reconstructed = librosa.istft(magnitude * np.exp(1j * phase), hop_length=128)
    return reconstructed[:len(y)].astype(np.float32)


def _default_effects():
    return {
        'time_stretch': _default_time_stretch,
        'pitch_shift': _default_pitch_shift,
        'spec_mask': _default_spec_mask,
    }


def apply_augmentation(name, y, sr, rng, effects=None):
    """按名称执行单个增强（参数在该增强文档区间内随机）。返回 float32 波形。"""
    if name not in AUGMENTATIONS:
        raise ValueError('未知增强类型 %r（可用: %s）' % (name, ','.join(AUGMENTATIONS)))
    impl = _default_effects()
    if effects:
        impl.update(effects)
    array = np.asarray(y, dtype=np.float32)
    if name == 'gain':
        return apply_gain(array, rng.uniform(-6.0, 6.0))
    if name == 'time_shift':
        return time_shift(array, sr, rng.uniform(-0.2, 0.2))
    if name == 'gaussian_noise':
        return add_gaussian_noise(array, rng.uniform(10.0, 25.0), rng)
    if name == 'reverb':
        return add_reverb(array, sr, rng.uniform(0.15, 0.6), rng)
    if name == 'time_stretch':
        out = impl['time_stretch'](array, rng.uniform(0.9, 1.1))
        return np.asarray(out, dtype=np.float32)
    if name == 'pitch_shift':
        out = impl['pitch_shift'](array, sr, rng.uniform(-2.0, 2.0))
        return np.asarray(out, dtype=np.float32)
    if name == 'dynamic_compress':
        return compress_dynamic(array, threshold_db=rng.uniform(-30.0, -12.0),
                                ratio=rng.uniform(2.0, 6.0))
    if name == 'spec_mask':
        out = impl['spec_mask'](array, sr, rng)
        return np.asarray(out, dtype=np.float32)
    if name == 'band_limit':
        if rng.random() < 0.5:
            return bandlimit(array, sr, high_hz=rng.uniform(1500.0, min(7000.0, sr * 0.45)))
        return bandlimit(array, sr, low_hz=rng.uniform(50.0, min(500.0, sr * 0.1)))
    if name == 'background_noise':
        return add_background_noise(array, sr, rng)
    return random_clip(array, rng)


def run_augment(args, effects=None):
    """批量生成增强样本并写 metadata_aug.csv；返回元数据行列表。"""
    if int(args.num_aug) < 1:
        raise ValueError('--num_aug 必须 >= 1，当前: %s' % args.num_aug)
    files = ac.find_audio_files(args.input_dir)
    os.makedirs(args.output_dir, exist_ok=True)
    rng = np.random.default_rng(resolve_seed(args.seed))
    rows = []
    for path in files:
        rel_path = os.path.relpath(path, args.input_dir)
        y, sr = ac.read_audio(path, sr=None)
        stem = ac.sanitize_rel_name(rel_path)
        for aug_id in range(1, int(args.num_aug) + 1):
            name = rng.choice(AUGMENTATIONS)
            augmented = apply_augmentation(name, y, sr, rng, effects=effects)
            out_path = os.path.join(args.output_dir, '%s_aug%d.wav' % (stem, aug_id))
            ac.write_wav_pcm16(out_path, np.clip(augmented, -1.0, 1.0), sr)
            rows.append({
                'rel_path': rel_path,
                'out_path': out_path,
                'sr': int(sr),
                'duration': round(len(augmented) / float(sr), 4),
                'aug_id': aug_id,
                'status': 'ok',
                'message': name,
            })
    ac.write_csv(os.path.join(args.output_dir, 'metadata_aug.csv'), METADATA_FIELDS, rows)
    return rows


def main(argv=None, effects=None):
    args = build_parser().parse_args(argv)
    rows = run_augment(args, effects=effects)
    print('音频增强完成：共生成 %d 条样本，输出目录 %s' % (len(rows), args.output_dir))
    return 0


if __name__ == '__main__':
    sys.exit(main())
