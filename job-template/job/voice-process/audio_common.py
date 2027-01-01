# -*- coding: utf-8 -*-
"""voice-process 音频清洗/增强/评估公共模块。

音频 I/O 与重采样/降噪/特征提取使用成熟开源库：
- librosa（ISC）重采样、VAD、静音裁剪、特征提取、时间拉伸/音高
- noisereduce（MIT）频谱减法降噪
- soundfile（BSD）16-bit PCM WAV 读写
本模块只保留参数解析、纯 numpy/scipy DSP 辅助与统计聚合（可在无重型依赖的宿主机单测）。
"""
import csv
import os

import numpy as np

AUDIO_EXTS = ('.wav', '.flac', '.mp3', '.m4a', '.ogg', '.aiff', '.aif')


def parse_exts(raw):
    """逗号分隔后缀串（不含点）→ ('.wav', '.flac', ...)；空值显式报错。"""
    items = [e.strip().lower().lstrip('.')
             for e in str(raw or '').replace('，', ',').split(',') if e.strip()]
    if not items:
        raise ValueError('音频后缀列表不能为空')
    return tuple('.' + item for item in items)


def find_audio_files(directory, exts=None):
    """递归扫描音频文件（排序稳定）；目录不存在 FileNotFoundError，空集 ValueError。"""
    if not directory or not os.path.isdir(directory):
        raise FileNotFoundError('音频目录不存在: %s' % directory)
    suffix_tuple = tuple(exts) if exts else AUDIO_EXTS
    found = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for name in sorted(files):
            if name.startswith('.'):
                continue
            if name.lower().endswith(suffix_tuple):
                found.append(os.path.join(root, name))
    found.sort()
    if not found:
        raise ValueError('目录 %s 下未找到音频文件（支持 %s）'
                         % (directory, ','.join(suffix_tuple)))
    return found


def read_audio(path, sr=None):
    """读取音频为单声道 float32（可选重采样到 sr）；I/O 依赖 soundfile，按需重采样依赖 librosa。"""
    import soundfile as sf
    data, file_sr = sf.read(path, dtype='float32', always_2d=False)
    data = to_mono(np.asarray(data, dtype=np.float32))
    if sr is not None and int(sr) != int(file_sr):
        import librosa
        data = librosa.resample(data, orig_sr=int(file_sr), target_sr=int(sr)).astype(np.float32)
        file_sr = int(sr)
    return data, int(file_sr)


def write_wav_pcm16(path, y, sr):
    """写 16-bit PCM WAV（自动创建父目录）。"""
    import soundfile as sf
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    sf.write(path, np.asarray(y, dtype=np.float32), int(sr), subtype='PCM_16')
    return path


def to_mono(y):
    array = np.asarray(y, dtype=np.float32)
    if array.ndim > 1:
        array = array.mean(axis=-1 if array.shape[0] < array.shape[1] else 0)
    return array.astype(np.float32)


def remove_dc(y):
    array = np.asarray(y, dtype=np.float32)
    if array.size == 0:
        return array
    return (array - float(array.mean())).astype(np.float32)


def rms(y):
    array = np.asarray(y, dtype=np.float32)
    if array.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(array, dtype=np.float64))))


def peak(y):
    array = np.asarray(y, dtype=np.float32)
    if array.size == 0:
        return 0.0
    return float(np.max(np.abs(array)))


def db_to_linear(db):
    return float(10.0 ** (float(db) / 20.0))


def linear_to_db(value, eps=1e-12):
    return float(20.0 * np.log10(max(float(value), eps)))


def rms_normalize(y, target_dbfs=-20.0, peak_limit=0.999):
    """RMS 响度归一化到 target_dbfs，并按 peak_limit 限幅防削波。返回 (y_norm, gain)。"""
    array = np.asarray(y, dtype=np.float32)
    current_rms = rms(array)
    if current_rms <= 1e-12:
        return array.copy(), 1.0
    gain = db_to_linear(target_dbfs) / current_rms
    current_peak = peak(array)
    if current_peak > 0 and current_peak * gain > peak_limit:
        gain = peak_limit / current_peak
    return (array * gain).astype(np.float32), float(gain)


def clipping_ratio(y, threshold=0.999):
    """削波率：|sample| >= threshold 的样本占比。"""
    array = np.asarray(y, dtype=np.float32)
    if array.size == 0:
        return 0.0
    return float(np.mean(np.abs(array) >= float(threshold)))


def _frames(array, frame_length=1024, hop_length=512):
    if array.size == 0:
        return np.zeros((0, frame_length), dtype=np.float32)
    if array.size < frame_length:
        padded = np.pad(array, (0, frame_length - array.size))
        return padded.reshape(1, frame_length)
    count = 1 + (array.size - frame_length) // hop_length
    strides = array.strides
    frames = np.lib.stride_tricks.as_strided(
        array, shape=(count, frame_length), strides=(strides[0] * hop_length, strides[0]))
    return frames


def frame_rms_db(y, frame_length=1024, hop_length=512):
    frames = _frames(np.asarray(y, dtype=np.float32), frame_length, hop_length)
    if frames.shape[0] == 0:
        return np.zeros(0, dtype=np.float32)
    energies = np.sqrt(np.mean(np.square(frames.astype(np.float64)), axis=1))
    return 20.0 * np.log10(np.maximum(energies, 1e-12))


def silence_ratio(y, threshold_db=-40.0, frame_length=1024, hop_length=512):
    """静音帧占比：帧 RMS 低于 threshold_db 的帧比例。"""
    levels = frame_rms_db(y, frame_length, hop_length)
    if levels.size == 0:
        return 1.0
    return float(np.mean(levels <= float(threshold_db)))


def estimate_snr_db(y, frame_length=1024, hop_length=512):
    """基于帧能量的信噪比估计：90 分位能量（语音）相对 10 分位能量（噪声底）。"""
    levels = frame_rms_db(y, frame_length, hop_length)
    active = levels[levels > -120.0]
    if active.size == 0:
        return 0.0
    noise = float(np.percentile(active, 10))
    signal = float(np.percentile(active, 90))
    return float(np.clip(signal - noise, 0.0, 120.0))


def bandpass_filter(y, sr, low_hz, high_hz, order=4):
    """Butterworth 带通滤波；截止频率超奈奎斯特显式报错（不静默裁剪参数）。"""
    if sr <= 0:
        raise ValueError('采样率必须为正数: %s' % sr)
    nyquist = sr / 2.0
    if not (0 < low_hz < high_hz):
        raise ValueError('带通截止频率需满足 0 < low < high，当前 low=%s high=%s' % (low_hz, high_hz))
    if high_hz >= nyquist:
        raise ValueError('带通高频 %sHz 必须小于奈奎斯特频率 %sHz（请调低 --bp_high_hz 或提高 --sr）'
                         % (high_hz, nyquist))
    from scipy.signal import butter, sosfilt
    sos = butter(order, [low_hz / nyquist, high_hz / nyquist], btype='bandpass', output='sos')
    return sosfilt(sos, np.asarray(y, dtype=np.float32)).astype(np.float32)


def sanitize_rel_name(rel_path):
    """相对路径转扁平输出文件名主干：去扩展名，分隔符/空白替换为下划线。"""
    stem = os.path.splitext(str(rel_path))[0]
    sanitized = stem.replace('\\', '_').replace('/', '_').replace(':', '_')
    sanitized = '_'.join(part for part in sanitized.split('_') if part)
    sanitized = sanitized.replace(' ', '_')
    if not sanitized:
        raise ValueError('无法从路径 %r 生成输出文件名' % rel_path)
    return sanitized


def check_audio_quality(duration, clipping, silence, min_dur, max_dur,
                        max_clipping_ratio, max_silence_ratio):
    """质量门禁（业务降级：不满足条件的音频跳过并记录原因）。返回 (ok, message)。"""
    reasons = []
    if duration < float(min_dur):
        reasons.append('duration %.3fs < min_dur %ss' % (duration, min_dur))
    if duration > float(max_dur):
        reasons.append('duration %.3fs > max_dur %ss' % (duration, max_dur))
    if clipping > float(max_clipping_ratio):
        reasons.append('clipping_ratio %.4f > %.4f' % (clipping, max_clipping_ratio))
    if silence > float(max_silence_ratio):
        reasons.append('silence_ratio %.4f > %.4f' % (silence, max_silence_ratio))
    return (not reasons), '; '.join(reasons)


def write_csv(path, fieldnames, rows):
    """写 UTF-8 带 BOM CSV（Excel 直接打开中文列名/路径不乱码）。"""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, '') for key in fieldnames})
    return path


def _round(value, digits=6):
    return round(float(value), digits)


def duration_stats(durations):
    """时长统计（秒）。"""
    values = np.asarray(durations, dtype=np.float64)
    if values.size == 0:
        raise ValueError('无时长数据')
    return {
        'num_clips': int(values.size),
        'total_duration_s': _round(values.sum()),
        'mean_s': _round(values.mean()),
        'std_s': _round(values.std()),
        'min_s': _round(values.min()),
        'max_s': _round(values.max()),
        'p50_s': _round(np.percentile(values, 50)),
        'p90_s': _round(np.percentile(values, 90)),
        'p95_s': _round(np.percentile(values, 95)),
    }


def _mean(records, key):
    values = [float(r[key]) for r in records if key in r]
    return _round(np.mean(values)) if values else 0.0


def _std(records, key):
    values = [float(r[key]) for r in records if key in r]
    return _round(np.std(values)) if values else 0.0


def aggregate_report(records):
    """把逐条音频指标聚合为评估报告分组统计（字段对齐官方 07-多媒体CV语音.md 输出）。"""
    if not records:
        raise ValueError('无音频评估记录')
    durations = [float(r['duration']) for r in records]
    return {
        'duration_stats': duration_stats(durations),
        'audio_quality_stats': {
            'peak_mean': _mean(records, 'peak'),
            'peak_max': _round(max(float(r['peak']) for r in records)),
            'rms_mean': _mean(records, 'rms'),
            'clip_ratio_mean': _mean(records, 'clipping_ratio'),
        },
        'snr_dynamics_stats': {
            'snr_db_mean': _mean(records, 'snr_db'),
            'snr_db_std': _std(records, 'snr_db'),
            'dynamic_range_db_mean': _mean(records, 'dynamic_range_db'),
            'silence_ratio_mean': _mean(records, 'silence_ratio'),
            'crest_factor_mean': _mean(records, 'crest_factor'),
            'loudness_lufs_mean': _mean(records, 'loudness_lufs'),
        },
        'spectral_stats': {
            'spectral_centroid_mean': _mean(records, 'spectral_centroid'),
            'spectral_bandwidth_mean': _mean(records, 'spectral_bandwidth'),
            'spectral_rolloff_mean': _mean(records, 'spectral_rolloff'),
            'spectral_flatness_mean': _mean(records, 'spectral_flatness'),
            'spectral_contrast_mean': _mean(records, 'spectral_contrast'),
        },
        'audio_features_stats': {
            'zero_crossing_rate_mean': _mean(records, 'zero_crossing_rate'),
            'mfcc_var_mean': _mean(records, 'mfcc_var'),
            'chroma_std_mean': _mean(records, 'chroma_std'),
        },
    }
