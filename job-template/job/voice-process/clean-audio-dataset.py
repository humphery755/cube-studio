# -*- coding: utf-8 -*-
"""音频数据集清洗（clean-audio-dataset.py）。

处理链：转单声道 → 重采样 → 频谱减法降噪（noisereduce）→ VAD 去非语音（librosa.effects.split）
→ 去直流偏移 → 带通滤波（scipy）→ 静音裁剪（librosa.effects.trim）→ RMS 响度归一化（防削波）
→ 质量门禁（时长/削波率/静音比例）→ 输出 16-bit PCM WAV（保持目录结构）+ metadata_clean.csv。
参数契约对齐官方 05-任务模板/07-多媒体CV语音.md voice-process 清洗节。
"""
import argparse
import os
import sys

import numpy as np

import audio_common as ac


def build_parser():
    parser = argparse.ArgumentParser('音频数据集清洗（标准化 16-bit PCM WAV）')
    parser.add_argument('--input_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/voice-process/LibriSpeech',
                        help='输入音频目录（递归扫描）')
    parser.add_argument('--output_dir', type=str,
                        default='/mnt/{{creator}}/pipeline/example/voice-process/cleaned',
                        help='输出目录（保持原目录结构）')
    parser.add_argument('--sr', type=int, default=16000,
                        help='目标采样率（16000/22050/44100/48000）')
    parser.add_argument('--trim_top_db', type=float, default=35.0,
                        help='静音裁剪阈值 dB（越大越激进，推荐 30-40）')
    parser.add_argument('--target_dbfs', type=float, default=-20.0,
                        help='RMS 归一化目标响度 dBFS（负值，常用 -20~-16）')
    parser.add_argument('--bp_low_hz', type=float, default=50.0, help='带通低截止 Hz')
    parser.add_argument('--bp_high_hz', type=float, default=7800.0, help='带通高截止 Hz')
    parser.add_argument('--min_dur', type=float, default=0.4, help='最短时长(秒)，超界跳过')
    parser.add_argument('--max_dur', type=float, default=30.0, help='最长时长(秒)，超界跳过')
    parser.add_argument('--max_clipping_ratio', type=float, default=0.01, help='最大削波率(0-1)')
    parser.add_argument('--max_silence_ratio', type=float, default=0.98, help='最大静音比例(0-1)')
    return parser


METADATA_FIELDS = ['rel_path', 'out_path', 'sr', 'duration', 'peak', 'rms',
                   'clipping_ratio', 'silence_ratio', 'snr_db', 'status', 'message']


def validate_args(args):
    if args.sr not in (16000, 22050, 44100, 48000):
        raise ValueError('--sr 仅支持 16000/22050/44100/48000，当前: %s' % args.sr)
    if args.bp_low_hz <= 0 or args.bp_low_hz >= args.bp_high_hz:
        raise ValueError('带通参数需满足 0 < --bp_low_hz < --bp_high_hz')
    if args.bp_high_hz >= args.sr / 2.0:
        raise ValueError('--bp_high_hz(%s) 必须小于奈奎斯特频率 %s' % (args.bp_high_hz, args.sr / 2.0))
    if args.min_dur <= 0 or args.max_dur <= args.min_dur:
        raise ValueError('需满足 0 < --min_dur < --max_dur')
    if not (0 <= args.max_clipping_ratio <= 1):
        raise ValueError('--max_clipping_ratio 必须在 [0,1] 内')
    if not (0 <= args.max_silence_ratio <= 1):
        raise ValueError('--max_silence_ratio 必须在 [0,1] 内')


def clean_waveform(y, sr, args, denoise=None, vad=None, trim=None):
    """对单条音频波形执行清洗链（DSP 顺序固定）。denoise/vad/trim 可注入桩函数便于单测。

    返回 (cleaned_float32, sr)。
    """
    if y is None or len(y) == 0:
        raise ValueError('输入音频为空')
    signal = ac.to_mono(y)
    signal = ac.remove_dc(signal)
    if denoise is not None:
        signal = np.asarray(denoise(signal, sr), dtype=np.float32)
    else:
        import noisereduce as nr
        signal = np.asarray(nr.reduce_noise(y=signal, sr=sr), dtype=np.float32)
    if vad is not None:
        signal = np.asarray(vad(signal, sr), dtype=np.float32)
    else:
        import librosa
        intervals = librosa.effects.split(signal, top_db=float(args.trim_top_db))
        if len(intervals) == 0:
            return np.zeros(0, dtype=np.float32), sr
        signal = np.concatenate([signal[start:end] for start, end in intervals]).astype(np.float32)
    signal = ac.bandpass_filter(signal, sr, args.bp_low_hz, args.bp_high_hz)
    if trim is not None:
        signal = np.asarray(trim(signal, sr), dtype=np.float32)
    else:
        import librosa
        trimmed, _index = librosa.effects.trim(signal, top_db=float(args.trim_top_db))
        signal = trimmed.astype(np.float32)
    signal, _gain = ac.rms_normalize(signal, target_dbfs=args.target_dbfs)
    return signal.astype(np.float32), sr


def build_metadata_row(rel_path, out_path, sr, signal, args):
    duration = len(signal) / float(sr) if sr else 0.0
    row = {
        'rel_path': rel_path,
        'out_path': out_path,
        'sr': int(sr),
        'duration': round(duration, 4),
        'peak': round(ac.peak(signal), 6),
        'rms': round(ac.rms(signal), 6),
        'clipping_ratio': round(ac.clipping_ratio(signal), 6),
        'silence_ratio': round(ac.silence_ratio(signal), 6),
        'snr_db': round(ac.estimate_snr_db(signal), 4),
        'status': '',
        'message': '',
    }
    ok, message = ac.check_audio_quality(
        duration, row['clipping_ratio'], row['silence_ratio'],
        args.min_dur, args.max_dur, args.max_clipping_ratio, args.max_silence_ratio)
    row['status'] = 'ok' if ok else 'skipped'
    row['message'] = message
    return row


def process_one(input_path, input_root, output_root, args):
    """处理单个文件：清洗、质量门禁、写出 WAV 与元数据行。"""
    rel_path = os.path.relpath(input_path, input_root)
    out_path = os.path.join(output_root, os.path.splitext(rel_path)[0] + '.wav')
    row = {field: '' for field in METADATA_FIELDS}
    row.update({'rel_path': rel_path, 'out_path': out_path, 'sr': int(args.sr)})
    y, sr = ac.read_audio(input_path, sr=args.sr)
    cleaned, sr = clean_waveform(y, sr, args)
    meta = build_metadata_row(rel_path, out_path, sr, cleaned, args)
    if meta['status'] == 'ok':
        ac.write_wav_pcm16(out_path, cleaned, sr)
    else:
        meta['out_path'] = ''
    return meta


def run_clean(args):
    """批量清洗目录并写 metadata_clean.csv；返回元数据行列表。"""
    validate_args(args)
    files = ac.find_audio_files(args.input_dir)
    os.makedirs(args.output_dir, exist_ok=True)
    rows = []
    for path in files:
        row = process_one(path, args.input_dir, args.output_dir, args)
        if row['status'] != 'ok':
            print('[audio-clean] skip %s: %s' % (row['rel_path'], row['message']))
        rows.append(row)
    ac.write_csv(os.path.join(args.output_dir, 'metadata_clean.csv'), METADATA_FIELDS, rows)
    return rows


def main(argv=None):
    args = build_parser().parse_args(argv)
    rows = run_clean(args)
    ok_count = sum(1 for row in rows if row['status'] == 'ok')
    print('音频清洗完成：共 %d 条，成功 %d，跳过 %d' % (len(rows), ok_count, len(rows) - ok_count))
    return 0


if __name__ == '__main__':
    sys.exit(main())
